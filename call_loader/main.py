from datetime import datetime, timedelta
import os
import pandas as pd
import schedule
import sys
import time
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from DSUploader import DataSphereUploader
from get_audiofiles import UISDownloader, wait_for_keypress
from preprocess_calls_full import AudioProcessor

class DownloadAndProcessCalls():
    def __init__(self, config, uis_credentials, os_credentials):
        self.config = config
        self.os_credentials = os_credentials

        self.audio_dir = config.get('download').get('output_folder')
        self.output_file = config.get('basic').get('filename')
        self.quality_thrs = 7
        self.model_size = config.get('whisper').get('model_size')
        self.transcribe_all = False  # True = transcribe all files, False = only transcribe high quality files

        if not os.path.exists(self.audio_dir):
            print(f"Директория '{self.audio_dir}' не существует!")

        if os.path.exists(self.output_file):
            print(f"Обнаружен существующий файл: {self.output_file}")
            print(f"Будет выполнена дозапись новых файлов")

        self.downloader = UISDownloader(config, uis_credentials)
        self.processor = AudioProcessor(model_size=self.model_size)

    def run_scheduler(self):
        if not self.config['schedule']['enabled']:
            print("Расписание отключено. Запускаю разовую загрузку...")
            self.download_and_process()
            return
        
        schedule_config = self.config['schedule']
        run_time = schedule_config['run_time']
        schedule_type = schedule_config['type']

        if schedule_type == 'twice a day':
            schedule.every().day.at(run_time).do(self.download_and_process)
            base = datetime.strptime(run_time, "%H:%M")
            second_time = (base + timedelta(hours=12)).strftime("%H:%M")
            schedule.every().day.at(second_time).do(self.download_and_process)
        
        elif schedule_type == 'daily':
            schedule.every().day.at(run_time).do(self.download_and_process)
            print(f"Настроено ежедневное выполнение в {run_time}")
            
        elif schedule_type == 'weekly':
            schedule.every().week.at(run_time).do(self.download_and_process)
            print(f"Настроено еженедельное выполнение в {run_time}")

        elif schedule_type == 'monthly':
            schedule.every(30).days.at(run_time).do(self.download_and_process)
            print(f"Настроено ежемесячное выполнение в {run_time}")

        while True:
            schedule.run_pending()
            time.sleep(60)

    def download_and_process(self):
        self.downloader.download_calls()
        result = self.processor.process_directory(
            input_dir=self.audio_dir,
            output_csv=self.output_file,
            quality_threshold=self.quality_thrs,
            transcribe_all=self.transcribe_all)

        fid = self.os_credentials.get('folder_id')
        api_key = self.os_credentials.get('api_key')
        static_access_key_id = self.os_credentials.get('static_access_key_id')
        static_access_key_secret = self.os_credentials.get('static_access_key_secret')
        bucket_name = config.get('datasphere').get('bucket_name')

        uploader = DataSphereUploader(folder_id=fid, api_key=api_key, access_key_id=static_access_key_id, access_secret_key=static_access_key_secret, bucket_name=bucket_name)

        df = pd.read_csv(self.output_file)
        result = uploader.upload_dataset(df, self.config.get('datasphere').get('dataset_prefix', 'calls'))
        print(f"Uploaded {len(df)} calls at {datetime.now()}")


if __name__ == '__main__':
    #try:
    with open('config.yaml', 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    with open('uis_credentials.yaml', 'r', encoding='utf-8') as f:
        uis_credentials = yaml.safe_load(f)

    with open('../os_credentials.yaml', 'r', encoding='utf-8') as f:
        os_credentials = yaml.safe_load(f)

    processor = DownloadAndProcessCalls(config, uis_credentials, os_credentials)
    processor.run_scheduler()
    #except Exception as e:
    #    print(e)
    #    wait_for_keypress()

    wait_for_keypress()