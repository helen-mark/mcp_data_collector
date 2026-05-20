import requests
import json
import os
import time
from datetime import datetime, timedelta
import yaml

class UISDownloader():
    def __init__(self, config, uis_credentials):
        self.config = config
        
        self.access_token = uis_credentials['access_token']
        self.base_url = uis_credentials['base_url']
        self.output_folder = self.config['download']['output_folder']
        
        if not os.path.exists(self.output_folder):
            os.makedirs(self.output_folder)

        self.method = "get.calls_report"


    def get_media_files(self, date_from, date_to):
        headers = {
            "Content-Type": "application/json; charset=UTF-8"
        }
        direction_value = self.config.get('filters').get('call_types')
        print(date_from, date_to, direction_value)
        payload = {
            "jsonrpc": "2.0",
            "id": 121212,
            "method": self.method,
            "params": {
                "access_token": self.access_token,
                "date_from": date_from,
                "date_till": date_to,
                "filter": {
                    "field": "direction",
                    "operator": "=",
                    "value": direction_value            
                }
            }
        }

        print(f"Method: {self.method}")

        json_payload = json.dumps(payload, ensure_ascii=False)
        headers["Content-Length"] = str(len(json_payload.encode('utf-8')))

        response = requests.post(self.base_url, headers=headers, data=json_payload, timeout=30)

        print(f"Response code: {response.status_code}")
        print(response.text)

        if response.status_code == 200:
                result = response.json()
                
                if 'error' in result:
                    return None
                
                if 'result' in result:
                    calls = result['result'].get('data', [])
                    print(f"Найдено входящих звонков: {len(calls)}")
                    
                    calls_with_records = []
                    for call in calls:
                        if call.get('call_records') or call.get('wav_call_records') or call.get('full_call_records'):
                            calls_with_records.append(call)
                    
                    print(f"Из них с записями: {len(calls_with_records)}")
                    
                    return calls_with_records
        else:
                return None
                

    def download_call_record(self, call, save_path):
        call_id = call.get('id')
        communication_id = call.get('communication_id', call_id)  
        start_time = call.get('start_time', '')
        
        call_records = call.get('call_records', [])
        wav_records = call.get('wav_call_records', [])
        full_records = call.get('full_call_records', [])
        
        if not (call_records or wav_records or full_records):
            print(f"Нет записей для звонка {call_id}")
            return False
        
        print(f"\nОбрабатываю звонок {call_id}:")
        
        downloaded = False
        
        if full_records and not downloaded:
            for record_id in full_records:
                url = f"https://media.comagic.ru/{communication_id}/{record_id}"
                print(f"    Пробую full запись: {url[:50]}...")
                
                filename = f"call_{call_id}_full_{record_id}.mp3"
                full_path = os.path.join(save_path, filename)    
                if os.path.exists(full_path):
                    print('File already exists')
                    downloaded = True
                    break
                if self.download_file(url, filename, save_path, start_time):
                    downloaded = True
                    break
        
        if call_records and not downloaded:
            for record_id in call_records:
                url = f"https://app.comagic.ru/system/media/talk/{communication_id}/{record_id}/"
                print(f"    Пробую mp3 запись: {url[:50]}...")
                
                filename = f"call_{call_id}_mp3_{record_id}.mp3"
                full_path = os.path.join(save_path, filename)    
                if os.path.exists(full_path):
                    print('File already exists')
                    downloaded = True
                    break
                if self.download_file(url, filename, save_path, start_time):
                    downloaded = True
                    break
        
        if wav_records and not downloaded:
            for record_id in wav_records:
                url = f"https://app.comagic.ru/system/media/wav/{communication_id}/{record_id}/"
                print(f"    Пробую wav запись: {url[:50]}...")
                
                filename = f"call_{call_id}_wav_{record_id}.wav"
                full_path = os.path.join(save_path, filename)    
                if os.path.exists(full_path):
                    print('File already exists')
                    downloaded = True
                    break
                if self.download_file(url, filename, save_path, start_time):
                    downloaded = True
                    break
        
        if not downloaded:
            print(f"Не удалось скачать запись для звонка {call_id}")
        
        return downloaded

    def download_file(self, url, filename, save_path, start_time):
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            
            response = requests.get(url, headers=headers, stream=True, timeout=60, allow_redirects=True)
            
            if response.status_code == 200:
                date_part = start_time[:10] if start_time else "unknown_date"
                time_part = start_time[11:19].replace(':', '-') if len(start_time) > 10 else "00-00-00"
                
                final_filename = f"{date_part}_{time_part}_{filename}"
                full_path = os.path.join(save_path, final_filename)
                
                with open(full_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                
                file_size = os.path.getsize(full_path) / 1024  # KB
                
                if file_size > 10:  # file > 10 KB
                    print(f"Сохранено: {final_filename} ({file_size:.1f} KB)")
                    return True
                else:
                    os.remove(full_path)
                    print(f"Файл слишком маленький (возможно, пустая запись)")
                    return False
            else:
                print(f"Ошибка HTTP {response.status_code}")
                return False
                
        except Exception as e:
            print(f"Ошибка: {e}")
            return False


    def download_calls(self):
        if self.config.get('schedule').get('enabled'):
            date_to = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            freq = self.config.get('schedule').get('type')
            if freq == 'daily':
                date_from = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
            elif freq == 'weekly':
                date_from = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
            elif freq == 'monthly':
                date_from = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        else:
            date_from = datetime.strptime(self.config.get('date_range').get('date_from'), "%Y-%m-%d").strftime("%Y-%m-%d %H:%M:%S")
            date_to = datetime.strptime(self.config.get('date_range').get('date_to'), "%Y-%m-%d").strftime("%Y-%m-%d %H:%M:%S")


        calls = self.get_media_files(date_from, date_to)

        if not calls:
            print("\nНет звонков с записями за указанный период")
            return
        
        print(f"\nНачинаю скачивание {len(calls)} записей...")
        print("-"*60)
        
        successful = 0
        failed = 0
        
        for i, call in enumerate(calls, 1):
            print(f"\n[{i}/{len(calls)}] Обработка звонка:")
            print(f" ID: {call.get('id')}")
            print(f" Время: {call.get('start_time')}")
            print(f" Номер: {call.get('contact_phone_number', 'неизвестно')}")
            print(f" Communication ID: {call.get('communication_id', call.get('id'))}")
            
            if call.get('call_records'):
                print(f" MP3 записи: {len(call.get('call_records'))}")
            if call.get('wav_call_records'):
                print(f" WAV записи: {len(call.get('wav_call_records'))}")
            if call.get('full_call_records'):
                print(f" Full записи: {len(call.get('full_call_records'))}")
            
            if self.download_call_record(call, self.output_folder):
                successful += 1
            else:
                failed += 1
            
            time.sleep(self.config.get('download').get('delay_between_downloads'))
        
        print("\n" + "="*60)
        print("СТАТИСТИКА:")
        print(f"Успешно скачано: {successful}")
        print(f"Не удалось скачать: {failed}")
        print(f"Папка сохранения: {self.output_folder}")
        print("="*60)
        
        if os.path.exists(self.output_folder):
            files = os.listdir(self.output_folder)
            if files:
                print(f"\nСкачанные файлы ({len(files)}):")
                for file in sorted(files)[:10]:
                    file_path = os.path.join(self.output_folder, file)
                    size = os.path.getsize(file_path) / 1024
                    print(f"  • {file} ({size:.1f} KB)")
                
                if len(files) > 10:
                    print(f"  ... и еще {len(files) - 10} файлов")
    

def wait_for_keypress():
    print("\nНажмите Enter для выхода...")
    input()

if __name__ == "__main__":
    with open('config.yaml', 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    d = UISDownloader(config)
    d.download_calls()
    wait_for_keypress()