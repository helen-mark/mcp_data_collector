import chardet
from datetime import datetime, timedelta
from dotenv import load_dotenv
import email
from email.header import decode_header
import html
import imaplib
import logging
import os
from openpyxl.utils import get_column_letter
import pandas as pd
from pathlib import Path
import re
import schedule
import ssl
import sys
import time
from typing import Dict, List, Any, Optional
import yaml

load_dotenv()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from DSUploader import DataSphereUploader

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()
    ]
)

class EmailCollector:
    def __init__(self, config, imap_credentials, os_credentials):
        self.config = config
        self._process_env_variables()

        self.os_credentials = os_credentials
        imap_config = imap_credentials
        self.filter_config = config.get("email_filter")
        
        try:
            self._connect_modern(imap_config)
        except Exception as e:
            logging.warning(f"Современное подключение не удалось: {e}. Пробуем устаревший режим...")
            try:
                self._connect_legacy(imap_config)
            except Exception as e2:
                logging.error(f"Устаревший режим тоже не удался: {e2}")
                self._connect_ultra_legacy(imap_config)

        
    def _process_env_variables(self):
        def replace_env_vars(obj):
            if isinstance(obj, dict):
                return {k: replace_env_vars(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [replace_env_vars(item) for item in obj]
            elif isinstance(obj, str) and obj.startswith('${') and obj.endswith('}'):
                env_var = obj[2:-1]
                return os.getenv(env_var, obj)
            else:
                return obj
        
        self.config = replace_env_vars(self.config)

    
    def set_temp_date_range(self, temp_start, temp_end):
        self._temp_start = temp_start
        self._temp_end = temp_end
    
    def get_date_range_old(self) -> tuple[Optional[datetime], Optional[datetime]]:
        if hasattr(self, '_temp_start') and self._temp_start:
            return self._temp_start, self._temp_end
        
        filter_config = self.config.get('email_filter')
        schedule_config = self.config.get('schedule')

        if schedule_config['enabled']:
            last_day_str = datetime.now().strftime("%d.%m.%Y")
            freq = schedule_config.get('frequency')
            if freq in ['daily', 'twice a day']:
                days_back = 1
            elif freq == 'weekly':
                days_back = 7
            elif freq == 'monthly':
                days_back = 30
            else:
                logging.critical('No such frequency supported!')
                days_back = 1
        else:
            last_day_str = filter_config.get('last_day')
            days_back = filter_config.get('days_back')
        
        end_date = None
        start_date = None
        
        if last_day_str and last_day_str != "":
            try:
                end_date = datetime.strptime(last_day_str, "%d.%m.%Y")
                start_date = end_date - timedelta(days=days_back - 1)
                start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
                end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)
            except ValueError as e:
                raise ValueError(f"Invalid last_day format. Expected DD.MM.YYYY, got: {last_day_str}")
        else:
            end_date = datetime.now()
            start_date = end_date - timedelta(days=days_back)
        
        return start_date, end_date
    
    def get_search_criteria(self) -> str:
        start_date, end_date = self.get_date_range()
        
        criteria = []
        
        if start_date and end_date:
            # IMAP uses date format: DD-MMM-YYYY!!
            start_str = start_date.strftime("%d-%b-%Y")
            next_day = end_date + timedelta(days=1) # not inclusive date
            end_str = next_day.strftime("%d-%b-%Y")
            
            criteria.append(f'(SINCE {start_str})')
            criteria.append(f'(BEFORE {end_str})')
            
            logging.info(f"Date range: {start_str} to {end_str} (excluding {end_str})")
            logging.info(f"This will get emails from {start_date.date()} to {end_date.date()}")
        
        search_string = ' '.join(criteria) if criteria else 'ALL'
        logging.info(f"IMAP search criteria: '{search_string}'")
        
        return search_string

    def _clean_html(self, text):
        """Полная очистка тела письма от мусора и ссылок"""
        
        # 1. Сначала очищаем HTML (если есть)
        text = re.sub(r'<[^>]+>', ' ', text)
        
        # 2. Декодируем HTML entities
        text = html.unescape(text)
        
        # 3. Удаляем все URL
        text = re.sub(r'https?://[^\s<>"{}|\\^`\[\]]+', '', text)
        
        # 4. Удаляем строки с трекинговыми параметрами
        lines = text.split('\n')
        clean_lines = []
        
        tracking_keywords = [
            'utm_source', 'utm_medium', 'utm_campaign',
            'bx_sender', 'track_mail', 'bitrix',
            'sender.eyJ', '%3F', '%3D', '%26',
            'vk.cc', 'ok.me', 'zen.yandex'
        ]
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
                
            if any(keyword in line.lower() for keyword in tracking_keywords):
                continue
                
            if len(line) > 100 and ('http' in line or 'https' in line or '.ru' in line):
                continue
                
            clean_lines.append(line)
        
        text = '\n'.join(clean_lines)
        
        text = re.sub(r'\s+', ' ', text)
        text = re.sub(r'\n\s*\n', '\n\n', text)
        
        return text.strip()
    
    def _connect_modern(self, imap_config):
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.set_ciphers('DEFAULT@SECLEVEL=1')
        
        # Разрешаем TLSv1, но с предупреждением
        try:
            context.minimum_version = ssl.TLSVersion.TLSv1
        except AttributeError:
            # Для старых версий Python
            context.options &= ~ssl.OP_NO_TLSv1
            context.options &= ~ssl.OP_NO_TLSv1_1
        
        self.imap = imaplib.IMAP4_SSL(
            imap_config['server'], 
            imap_config.get('port', 993),
            ssl_context=context
        )
        self.imap.login(imap_config['username'], imap_config['password'])
        logging.info("✅ Подключено (современный режим)")
    
    def _connect_legacy(self, imap_config):
        """Устаревший режим для старых серверов"""
        # Создаем контекст с нуля с минимальными требованиями
        context = ssl.SSLContext(ssl.PROTOCOL_TLS)
        
        # Отключаем все проверки безопасности
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        
        # Включаем все протоколы
        try:
            context.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        except AttributeError:
            # Для старых Python
            context.options &= ~ssl.OP_NO_SSLv3
            context.options &= ~ssl.OP_NO_TLSv1
            context.options &= ~ssl.OP_NO_TLSv1_1
        
        # Используем очень слабые шифры
        context.set_ciphers('ALL:@SECLEVEL=0')
        
        # Добавляем поддержку старых сигнатур
        try:
            # Для OpenSSL 1.1.1+
            if hasattr(ssl, 'OP_ENABLE_MIDDLEBOX_COMPAT'):
                context.options |= ssl.OP_ENABLE_MIDDLEBOX_COMPAT
            if hasattr(ssl, 'OP_LEGACY_SERVER_CONNECT'):
                context.options |= ssl.OP_LEGACY_SERVER_CONNECT
        except:
            pass
        
        self.imap = imaplib.IMAP4_SSL(
            imap_config['server'], 
            imap_config.get('port', 993),
            ssl_context=context
        )
        self.imap.login(imap_config['username'], imap_config['password'])
        logging.info("✅ Подключено (устаревший режим)")
    
    def _connect_ultra_legacy(self, imap_config):
        import socket
        
        logging.warning("Пробуем максимально небезопасный режим!")
        
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(30)
        sock.connect((imap_config['server'], imap_config.get('port', 993)))
        
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        
        try:
            context.options &= ~ssl.OP_NO_SSLv3
        except:
            pass
        
        context.set_ciphers('ALL:@SECLEVEL=0')
        
        ssl_sock = context.wrap_socket(sock, server_hostname=imap_config['server'])
        
        self.imap = imaplib.IMAP4_SSL(imap_config['server'])
        self.imap.sock = ssl_sock
        self.imap.file = ssl_sock.makefile('rb')
        
        self.imap.login(imap_config['username'], imap_config['password'])
        logging.info("Подключено (ультра-устаревший режим)")

    def _parse_date(self, date_str: str) -> Optional[datetime]:
        try:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(date_str)
        except:
            try:
                return datetime.strptime(date_str, '%a, %d %b %Y %H:%M:%S %z')
            except:
                return datetime.now()

    def _has_attachments(self, msg) -> bool:
        if msg.is_multipart():
            for part in msg.walk():
                content_disposition = str(part.get("Content-Disposition"))
                if "attachment" in content_disposition:
                    return True
        return False

    def _apply_filters(self, df: pd.DataFrame) -> pd.DataFrame:
        from_addresses = self.filter_config.get('from_addresses', [])
        if from_addresses:
            pattern = '|'.join(from_addresses)
            df = df[df['from'].str.contains(pattern, case=False, na=False)]
        
        subject_keywords = self.filter_config.get('subject_keywords', [])
        if subject_keywords:
            pattern = '|'.join(subject_keywords)
            df = df[df['subject'].str.contains(pattern, case=False, na=False)]
        
        return df
    
    def update_emails(self, df) -> pd.DataFrame:
        all_emails = []
        
        folders = self.filter_config.get('folders', ['INBOX'])
        
        search_criteria = self.get_search_criteria()
        start_date, end_date = self.get_date_range()
        
        date_range_str = "unknown range"
        if start_date and end_date:
            date_range_str = f"{start_date.strftime('%d.%m.%Y')} to {end_date.strftime('%d.%m.%Y')}"
        
        logging.info(f"Fetching emails from {date_range_str}")
        
        # Получаем основные письма за период
        for folder in folders:
                folder_emails = self._fetch_from_folder_with_criteria(folder, search_criteria)
                all_emails.extend(folder_emails)
                logging.info(f"Fetched {len(folder_emails)} emails from {folder} for period {date_range_str}")

        
        # Находим непрочитанные письма в существующем DataFrame
        previously_unread = df[df['is_read'] == False].copy()  # Используем булево сравнение
        
        if not previously_unread.empty:
            logging.info(f'Have {len(previously_unread)} unread emails in the initial df')
            
            # Получаем уникальные даты непрочитанных писем
            dates_unread = pd.to_datetime(
                previously_unread['date'], 
                utc=True
            ).dt.date.unique()
            
            logging.info(f'Unread emails found for dates: {dates_unread}')
            
            # Для каждой даты с непрочитанными письмами получаем свежие данные
            for dt in dates_unread:
                criteria = []
                start_str = dt.strftime("%d-%b-%Y")
                next_day = dt + timedelta(days=1)
                end_str = next_day.strftime("%d-%b-%Y")
                
                criteria.append(f'(SINCE {start_str})')
                criteria.append(f'(BEFORE {end_str})')
                criteria = ' '.join(criteria)
                
                for folder in folders:
                    try:
                        folder_emails = self._fetch_from_folder_with_criteria(folder, criteria)
                        all_emails.extend(folder_emails)
                        logging.info(f"Fetched {len(folder_emails)} emails from {folder} for date {dt}")
                    except Exception as e:
                        logging.error(f"Error fetching from folder {folder}: {e}")
        
        if all_emails:
            new_df = pd.DataFrame(all_emails)
            new_df['date'] = pd.to_datetime(new_df['date'], utc=True)
            
            df['date'] = pd.to_datetime(df['date'], utc=True)
            
            if 'message_id' in df.columns and 'message_id' in new_df.columns:
                new_status = dict(zip(new_df['message_id'], new_df['is_read']))
                
                for idx, row in df.iterrows():
                    msg_id = row['message_id']
                    if msg_id in new_status:
                        df.at[idx, 'is_read'] = new_status[msg_id]
                
                existing_ids = set(df['message_id'].dropna())
                new_emails = new_df[~new_df['message_id'].isin(existing_ids)]
                
                if not new_emails.empty:
                    logging.info(f"Adding {len(new_emails)} new emails")
                    df = pd.concat([df, new_emails], ignore_index=True)
                else:
                    logging.info("No new emails to add")
            else:
                df = pd.concat([df, new_df], ignore_index=True)
        
        return df

    def filter_and_clean_emails(self, df):        
        if df.empty:
            return df

        # Фильтруем автоответы
        auto_patterns = ['автоответ', 'autoreply', 'out of office']
        df = df[~df['subject'].str.contains('|'.join(auto_patterns), case=False, na=False)]
        
        # Фильтруем роботов
        robot_patterns = ['no-reply', 'donotreply', 'noreply', 'robot', '@mailer']
        df = df[~df['from'].str.contains('|'.join(robot_patterns), case=False, na=False)]
        
        # Фильтруем внутренние адреса
        internal_patterns = ['@bleskincare', '@elisrus']
        df = df[~df['from'].str.contains('|'.join(internal_patterns), case=False, na=False)]

        # Удаляем дубликаты, сохраняя прочитанные версии
        if 'message_id' in df.columns:
            # Сортируем так, чтобы прочитанные были первыми
            df = df.sort_values(
                ['message_id', 'is_read'],
                ascending=[True, False]  # False first for is_read (True > False)
            ).drop_duplicates(subset=['message_id'], keep='first', ignore_index=True)
        else:
            # Запасной вариант по body
            df = df.sort_values(
                ['is_read'],
                ascending=[False]  # Прочитанные первыми
            ).drop_duplicates(subset=['body'], keep='first', ignore_index=True)
        
        logging.info(f"After filtering: {len(df)} emails remain")
        
        return df.sort_values('date', ascending=False)

    def _fetch_from_folder_with_criteria(self, folder: str, search_criteria: str) -> List[Dict]:
        self.imap.select(folder)
        
        result, data = self.imap.search(None, search_criteria)
        
        emails = []
        for num in data[0].split():
            try:
                result, msg_data = self.imap.fetch(num, '(BODY.PEEK[])')
                result_f, flags_data = self.imap.fetch(num, '(FLAGS)')
                flags = flags_data[0].decode() if flags_data[0] else ''
                is_read = '\\Seen' in flags
                msg = email.message_from_bytes(msg_data[0][1])
                
                subject_parts = decode_header(msg.get('Subject', ''))
                subject = ''
                for part, encoding in subject_parts:
                    if isinstance(part, bytes):
                        try:
                            if encoding:
                                subject += part.decode(encoding, errors='replace')
                            else:
                                subject += self._try_multiple_encodings(part)
                        except:
                            subject += part.decode('utf-8', errors='replace')
                    else:
                        subject += str(part)
                subject_upper = subject.upper()
                #skip_patterns = ['RE:', 'FWD:', 'R:', 'FW:', 'RE[', 'FWD[', 'ПЕРЕСЛАНО']

                skip_patterns = ['FWD:', 'FW:', 'FWD[', 'ПЕРЕСЛАНО']
                
                if any(pattern in subject_upper for pattern in skip_patterns):
                    logging.info(f"Skipping: {subject[:50]}...")
                    continue

                from_addr = msg.get('From', '')
                if isinstance(from_addr, bytes):
                    from_addr = self._try_multiple_encodings(from_addr)
                elif isinstance(from_addr, str):
                    from_parts = decode_header(from_addr)
                    from_addr = ''
                    for part, encoding in from_parts:
                        if isinstance(part, bytes):
                            try:
                                if encoding:
                                    from_addr += part.decode(encoding, errors='replace')
                                else:
                                    from_addr += self._try_multiple_encodings(part)
                            except:
                                from_addr += part.decode('utf-8', errors='replace')
                        else:
                            from_addr += str(part)
                
                to_addr = msg.get('To', '')
                if isinstance(to_addr, bytes):
                    to_addr = self._try_multiple_encodings(to_addr)
                
                email_date = self._parse_date(msg.get('Date', ''))
                
                email_data = {
                    'message_id': msg.get('Message-ID', ''),
                    'date': email_date,
                    'date_str': email_date.strftime('%Y-%m-%d %H:%M:%S') if email_date else '',
                    'from': from_addr,
                    'to': to_addr,
                    'subject': subject,
                    'body': self._get_email_body(msg),
                    'folder': folder,
                    'labels': msg.get('X-Labels', ''),
                    'has_attachments': self._has_attachments(msg),
                    'is_read': is_read
                }
                
                emails.append(email_data)
                logging.info(f"Processed email {num}: {subject[:50]}...")
                
            except Exception as e:
                logging.error(f"Error processing email {num}: {e}")
                continue
        
        return emails
    
    def _decode_payload(self, payload, part):       
        charset = part.get_content_charset()
        
        if charset:
            try:
                return payload.decode(charset, errors='replace')
            except:
                logging.warning(f"Failed to decode with charset {charset}")
        
        detected = chardet.detect(payload)
        if detected and detected['encoding']:
            try:
                return payload.decode(detected['encoding'], errors='replace')
            except:
                pass
        
        for enc in ['utf-8', 'windows-1251', 'koi8-r', 'iso-8859-1']:
            try:
                return payload.decode(enc, errors='replace')
            except:
                continue
        
        return payload.decode('utf-8', errors='ignore')


    def _get_email_body(self, msg):
        try:
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                        payload = part.get_payload(decode=True)
                        if payload:
                            logging.info(f"DEBUG - Found text/plain, size={len(payload)}")
                            text = self._decode_payload(payload, part)
                            return self._clean_html(text)
                
                for part in msg.walk():
                    if part.get_content_type() == "text/html" and "attachment" not in str(part.get("Content-Disposition", "")):
                        payload = part.get_payload(decode=True)
                        if payload:
                            logging.info(f"DEBUG - Found text/html, size={len(payload)}")
                            html = self._decode_payload(payload, part)
                            return self._clean_html(html)
            
            else:
                logging.info(f"DEBUG - Simple message")
                payload = msg.get_payload(decode=True)
                if payload:
                    text = self._decode_payload(payload, msg)
                else:
                    text = str(msg.get_payload())
                return self._clean_html(text)

        
        except Exception as e:
            logging.error(f"Error in _get_email_body: {e}")
        
        return ""

    def _try_multiple_encodings(self, payload):
        encodings = ['utf-8', 'windows-1251', 'koi8-r', 'iso-8859-1', 'cp1252', 'latin1']
        
        for encoding in encodings:
            try:
                decoded = payload.decode(encoding, errors='strict')
                logging.info(f"Successfully decoded with {encoding}")
                return decoded
            except UnicodeDecodeError:
                continue
            except Exception:
                continue
        
        return payload.decode('utf-8', errors='replace')
    
    def close(self):
        self.imap.close()
        self.imap.logout()

    def save_to_excel_safe(self, df, filename='emails.xlsx', sheet_name='Emails'):
        try:
            df_str = df.astype(str)
            
            def escape_excel_formula(value):
                if value and isinstance(value, str):
                    # Dangerous symbols for Excel
                    dangerous_start = ('=', '+', '-', '@', '\t', '\r', '\n')
                    if value and value[0] in dangerous_start:
                        return "'" + value
                    if value and value[0].isdigit() and any(c in value for c in ['/', '-', ':']):
                        return "'" + value
                return value
            
            for col in df_str.columns:
                df_str[col] = df_str[col].apply(escape_excel_formula)
            
            for col in df_str.columns:
                df_str[col] = df_str[col].str[:32767]  # Excel limit per cell?
            
            file_exists = os.path.isfile(filename)
            
            if file_exists:
                #existing_df = pd.read_excel(filename, sheet_name=sheet_name, dtype=str)
                combined_df = df_str.sort_values('date', ascending=False)

                with pd.ExcelWriter(filename, engine='openpyxl', mode='w') as writer:
                    combined_df.to_excel(writer, 
                                    sheet_name=sheet_name, 
                                    index=False,
                                    na_rep='')
                    
                    workbook = writer.book
                    worksheet = writer.sheets[sheet_name]
                    
                    for row in worksheet.iter_rows(min_row=1, max_row=len(combined_df)+1):
                        for cell in row:
                            cell.number_format = '@'
                    
                    for column in worksheet.columns:
                        max_length = 0
                        column_letter = get_column_letter(column[0].column)
                        for cell in column:
                            try:
                                if cell.value and len(str(cell.value)) > max_length:
                                    max_length = len(str(cell.value))
                            except:
                                pass
                        adjusted_width = min(max_length + 2, 80)
                        worksheet.column_dimensions[column_letter].width = adjusted_width
                
                print(f"\n Excel файл обновлен: {filename}")
                print(f"   Всего стало записей: {len(combined_df)}")
                
            else:
                with pd.ExcelWriter(filename, engine='openpyxl') as writer:
                    df_str.to_excel(writer, 
                                sheet_name=sheet_name, 
                                index=False,
                                na_rep='')
                    
                    workbook = writer.book
                    worksheet = writer.sheets[sheet_name]
                    
                    for row in worksheet.iter_rows(min_row=1, max_row=len(df_str)+1):
                        for cell in row:
                            cell.number_format = '@'
                    
                    for column in worksheet.columns:
                        max_length = 0
                        column_letter = get_column_letter(column[0].column)
                        for cell in column:
                            try:
                                if cell.value and len(str(cell.value)) > max_length:
                                    max_length = len(str(cell.value))
                            except:
                                pass
                        adjusted_width = min(max_length + 2, 80)
                        worksheet.column_dimensions[column_letter].width = adjusted_width
                
                print(f"\n Excel файл создан: {filename}")
                print(f"   Записей: {len(df_str)}")
            
            print(f"   Все ячейки в текстовом формате, формулы отключены")
            return True
            
        except Exception as e:
            print(f" Ошибка Excel: {e}")
            return False
        
    def get_date_range(self) -> tuple[Optional[datetime], Optional[datetime]]:
        if hasattr(self, '_temp_start') and self._temp_start:
            return self._temp_start, self._temp_end
        
        filter_config = self.config.get('email_filter')
        schedule_config = self.config.get('schedule')

        if schedule_config.get('enabled', False):
            freq = schedule_config.get('frequency')
            if freq == 'twice a day':
                days_back = 1
            elif freq == 'daily':
                days_back = 1
            elif freq == 'weekly':
                days_back = 7
            elif freq == 'monthly':
                days_back = 30
            else:
                logging.warning(f'Unknown frequency: {freq}, using default 1 day')
                days_back = 1
            
            end_date = datetime.now()
            start_date = end_date - timedelta(days=days_back)
        else:
            last_day_str = filter_config.get('last_day')
            days_back = filter_config.get('days_back', 1)
            
            if last_day_str and last_day_str.strip():
                try:
                    end_date = datetime.strptime(last_day_str, "%d.%m.%Y")
                    start_date = end_date - timedelta(days=days_back - 1)
                except ValueError as e:
                    raise ValueError(f"Invalid last_day format. Expected DD.MM.YYYY, got: {last_day_str}")
            else:
                end_date = datetime.now()
                start_date = end_date - timedelta(days=days_back)
        
        start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)
        
        logging.info(f"Date range calculated: {start_date.strftime('%d.%m.%Y %H:%M:%S')} to {end_date.strftime('%d.%m.%Y %H:%M:%S')}")
        
        return start_date, end_date

    def collect_and_upload_batched(self):
        try:
            filter_config = self.config.get('email_filter')
            schedule_config = self.config.get('schedule')
            
            if schedule_config.get('enabled', False):
                freq = schedule_config.get('frequency')
                if freq == 'twice a day' or freq == 'daily':
                    days_back = 1
                elif freq == 'weekly':
                    days_back = 7
                elif freq == 'monthly':
                    days_back = 30
                else:
                    days_back = 1
                
                end_date = datetime.now()
                start_date = end_date - timedelta(days=days_back)
            else:
                last_day_str = filter_config.get('last_day')
                days_back = filter_config.get('days_back', 1)
                
                if last_day_str and last_day_str.strip():
                    end_date = datetime.strptime(last_day_str, "%d.%m.%Y")
                    start_date = end_date - timedelta(days=days_back - 1)
                else:
                    end_date = datetime.now()
                    start_date = end_date - timedelta(days=days_back)
            
            start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
            end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)
            
            batch_size = filter_config.get('batch_size_days', 5)
            
            logging.info(f"Starting email collection from {start_date.strftime('%d.%m.%Y')} to {end_date.strftime('%d.%m.%Y')}")
            logging.info(f"Total days to process: {(end_date - start_date).days + 1}")
            logging.info(f"Batch size: {batch_size} days")
                        
            total_days = (end_date - start_date).days + 1
            num_batches = (total_days + batch_size - 1) // batch_size
            logging.info(f"Will process in {num_batches} batches")
            
            excel_file = self.config.get("basic").get("filename")
            if os.path.exists(excel_file):
                logging.info(f"Loading existing data from {excel_file}")
                df = pd.read_excel(excel_file)
                logging.info(f"Loaded {len(df)} existing records")
            else:
                logging.info(f"No existing file found, starting fresh")
                df = pd.DataFrame()
            
            current_start = start_date
            
            for batch_num in range(num_batches):
                batch_end = min(current_start + timedelta(days=batch_size - 1), end_date)
                
                logging.info(f"\n{'='*50}")
                logging.info(f"Batch {batch_num + 1}/{num_batches}: {current_start.strftime('%d.%m.%Y')} to {batch_end.strftime('%d.%m.%Y')}")
                
                self.set_temp_date_range(current_start, batch_end)
                
                # ВАЖНО: df содержит все предыдущие данные и обновляется каждый батч
                df = self.update_emails(df)
                
                if not df.empty:
                    df = self.filter_and_clean_emails(df)
                    
                    logging.info(f"Total records after batch {batch_num + 1}: {len(df)}")
                    
                    self.save_to_excel_safe(df, excel_file)
                    
                    logging.info(f"Batch {batch_num + 1} saved. Total emails: {len(df)}")
                else:
                    logging.info(f"No emails in batch {batch_num + 1}")
                
                current_start = batch_end + timedelta(days=1)
                
                if batch_num < num_batches - 1:
                    logging.info(f"Waiting 3 seconds before next batch...")
                    time.sleep(3)
            
            self.close()
            
            if not df.empty and 'date' in df.columns:
                dates = pd.to_datetime(df['date'], errors='coerce')
                unique_dates = dates.dt.date.dropna().unique()
                logging.info(f"\n{'='*50}")
                logging.info(f"COLLECTION COMPLETE!")
                logging.info(f"Total emails: {len(df)}")
                logging.info(f"Unique dates: {len(unique_dates)}")
                logging.info(f"Date range: {dates.min().strftime('%d.%m.%Y')} - {dates.max().strftime('%d.%m.%Y')}")
                logging.info(f"Saved to: {excel_file}")
            
            if not df.empty and self.config.get('datasphere'):
                try:
                    fid = self.os_credentials.get('folder_id')
                    api_key = self.os_credentials.get('api_key')
                    access_key_id = self.os_credentials.get('static_access_key_id')
                    static_access_key_secret = self.os_credentials.get('static_access_key_secret')
                    bucket_name = self.config.get('datasphere').get('bucket_name')

                    uploader = DataSphereUploader(
                        folder_id=fid, 
                        api_key=api_key, 
                        access_key_id=access_key_id, 
                        access_secret_key=static_access_key_secret, 
                        bucket_name=bucket_name
                    )
                    
                    dataset_prefix = self.config.get('datasphere').get('dataset_prefix', 'mail')
                    result = uploader.upload_dataset(df, dataset_prefix)
                    
                    logging.info(f"Successfully uploaded {len(df)} emails to DataSphere at {datetime.now()}")
                except Exception as e:
                    logging.error(f"Failed to upload to DataSphere: {e}", exc_info=True)
            
        except Exception as e:
            logging.error(f"Error in collect_and_upload_batched: {e}", exc_info=True)
            logging.info("Progress saved in Excel file")
        
    def collect_and_upload(self):       
            start_date, end_date = self.get_date_range()
            if start_date and end_date:
                logging.info(f"Fetching emails from {start_date.strftime('%d.%m.%Y')} to {end_date.strftime('%d.%m.%Y')}")
            else:
                logging.info("Fetching emails with default date range")
            
            df_prev = pd.read_excel(self.config.get("basic").get("filename"))

            df = self.update_emails(df_prev)
            df = self.filter_and_clean_emails(df)
            self.close()

            self.save_to_excel_safe(df)
            fid = self.os_credentials.get('folder_id')
            api_key = self.os_credentials.get('api_key')
            access_key_id = self.os_credentials.get('static_access_key_id')
            static_access_key_secret = self.os_credentials.get('static_access_key_secret')
            bucket_name = self.config.get("datasphere").get('bucket_name')

            uploader = DataSphereUploader(folder_id=fid, api_key=api_key, access_key_id=access_key_id, access_secret_key=static_access_key_secret, bucket_name=bucket_name)
            result = uploader.upload_dataset(df, self.config.get("datasphere").get('dataset_prefix'))
            
            print(f"Uploaded {len(df)} emails at {datetime.now()}")


def main():
    with open('config.yaml', 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    with open('imap_credentials.yaml', 'r', encoding='utf-8') as f:
        imap_credentials = yaml.safe_load(f)

    with open('../os_credentials.yaml', 'r', encoding='utf-8') as f:
        os_credentials = yaml.safe_load(f)

    scheduler = config.get('schedule')
    collector = EmailCollector(config, imap_credentials, os_credentials)

    if scheduler['enabled']:
        load_time = scheduler['time']
        freq = scheduler['frequency']

        if freq == 'twice a day':
            schedule.every().day.at(load_time).do(collector.collect_and_upload)
            base = datetime.strptime(load_time, "%H:%M")
            second_time = (base + timedelta(hours=12)).strftime("%H:%M")
            schedule.every().day.at(second_time).do(collector.collect_and_upload)
        elif freq == 'daily':
            schedule.every().day.at(load_time).do(collector.collect_and_upload)
        elif freq == 'weekly':
            schedule.every().week.at(load_time).do(collector.collect_and_upload)
        elif freq == 'monthly':
            schedule.every(30).days.at(load_time).do(collector.collect_and_upload)

        while True:
            schedule.run_pending()
            time.sleep(60)
    else:
        collector.collect_and_upload_batched()


if __name__ == '__main__':
    main()