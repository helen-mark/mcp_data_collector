import requests
from datetime import datetime
import io
import boto3
import json

class DataSphereUploader:
    def __init__(self, folder_id, api_key, access_key_id, access_secret_key, bucket_name):
        self.folder_id = folder_id
        self.api_key = api_key
        self.key_id = access_key_id
        self.secret_key = access_secret_key
        self.bucket_name = bucket_name
        self.headers = {
            'Authorization': f'Api-Key {api_key}',
            'Content-Type': 'application/json'
        }
    
    def upload_dataset(self, df, data_name):
        json_buffer = io.StringIO()
        df.to_json(json_buffer, orient='records', force_ascii=False)
        json_buffer.seek(0)
        session = boto3.session.Session()
        s3 = session.client(
            's3',
            endpoint_url=f"https://storage.yandexcloud.net/",
            aws_access_key_id=self.key_id,
            aws_secret_access_key=self.secret_key
        )
        s3.put_object(
        Bucket=self.bucket_name,
        Key= data_name+'.json',
        Body=json_buffer.getvalue().encode('utf-8'),
        ContentType='application/json; charset=utf-8'
        )
       
        return
    
    def upload_dataset_csv(self, df, dataset_name):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"emails_{timestamp}.csv"
        
        df.to_csv(filename, 
                index=False, 
                encoding='utf-8-sig',
                sep=';')
        
        upload_url = f"https://datasphere.yandex.ru/api/v1/folders/{self.folder_id}/datasets/upload"
        
        with open(filename, 'rb') as f:
            files = {'file': (filename, f, 'text/csv')}
            response = requests.post(upload_url, headers=self.headers, files=files)
        
        return response.json()

    
    def create_dataset_from_s3(self, s3_path, dataset_name):
     
        create_url = f"https://datasphere.yandex.ru/api/v1/folders/{self.folder_id}/datasets"
        
        payload = {
            "name": dataset_name,
            "description": f"Email dataset created at {datetime.now()}",
            "source": {
                "type": "s3",
                "path": s3_path
            }
        }
        
        response = requests.post(create_url, headers=self.headers, json=payload)
        return response.json()
    