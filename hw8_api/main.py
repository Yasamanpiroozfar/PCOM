"""FastAPI implementation of the PCOM automated prediction protocol (HW8)."""
import io
import logging

import pandas as pd
import requests
from fastapi import FastAPI, BackgroundTasks
from pydantic import BaseModel

from prediction.predict_hw8 import predict_rows

LOG = logging.getLogger('pcom.hw8')
app = FastAPI(title='PCOM-01 HW8 Vulnerability Prediction')


class EvaluationBody(BaseModel):
    testdata_download_endpoint: str
    prediction_upload_endpoint: str


def run_model(data: pd.DataFrame) -> pd.DataFrame:
    if data.empty:
        raise ValueError('Empty input CSV')
    return pd.DataFrame([predict_rows(data.fillna('').astype(str).to_dict(orient='records'))])


def start_prediction(download_url: str, upload_url: str):
    try:
        download = requests.get(download_url, timeout=30)
        download.raise_for_status()
        df = pd.read_csv(io.StringIO(download.text), sep=',', decimal='.',
                         dtype=str, keep_default_na=False)
        result = run_model(df)
        if len(result) != 1:
            raise ValueError('Prediction output must be one row')
        payload = {'predictions': ('prediction.csv', result.to_csv(index=False), 'text/csv')}
        upload = requests.post(upload_url, files=payload, timeout=30)
        upload.raise_for_status()
        LOG.info('HW8 prediction uploaded, HTTP %s', upload.status_code)
    except Exception:
        LOG.exception('HW8 prediction/upload failure')


@app.get('/health', status_code=200)
@app.get('/healthy', status_code=200)
async def health():
    return {'health': 'up'}


@app.post('/predict', status_code=200)
async def predict(body: EvaluationBody, background_tasks: BackgroundTasks):
    background_tasks.add_task(start_prediction, body.testdata_download_endpoint,
                              body.prediction_upload_endpoint)
    return {'status': 'prediction started'}
