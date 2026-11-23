"""FastAPI implementation of riehlegroup/pcom-course-setup's HTTP contract.

Start from the repository root:
    python -m uvicorn hw6_api.main_softcap:app --host 0.0.0.0 --port 8000
"""
import io
import logging

import pandas as pd
import requests
from fastapi import BackgroundTasks, FastAPI
from pydantic import BaseModel

from prediction.predict_hw6_softcap import predict_rows

LOG = logging.getLogger('pcom.hw6')
app = FastAPI(title='PCOM-01 Vulnerability Prediction')


class EvaluationBody(BaseModel):
    testdata_download_endpoint: str
    prediction_upload_endpoint: str


def run_model(df: pd.DataFrame) -> pd.DataFrame:
    """Exactly one result row, with the five official target column names."""
    if df.empty:
        raise ValueError('Empty prediction input')
    # Preserve strings and missing values as the original CSV parser expects.
    rows = df.fillna('').astype(str).to_dict(orient='records')
    return pd.DataFrame([predict_rows(rows)])


def start_prediction(download_url: str, upload_url: str) -> None:
    """Download CSV, run inference, upload multipart field 'predictions'."""
    try:
        response = requests.get(download_url, timeout=30)
        response.raise_for_status()
        # Read as text to avoid unwanted numeric conversion and NaN changes.
        input_df = pd.read_csv(io.StringIO(response.text),
                               sep=',', decimal='.', dtype=str,
                               keep_default_na=False)
        prediction_df = run_model(input_df)
        if len(prediction_df) != 1:
            raise ValueError('Model must produce exactly one output row')
        csv_text = prediction_df.to_csv(index=False, sep=',', decimal='.')
        payload = {'predictions': ('prediction.csv', csv_text, 'text/csv')}
        submission = requests.post(upload_url, files=payload, timeout=30)
        submission.raise_for_status()
        LOG.info('Successfully uploaded prediction: HTTP %s', submission.status_code)
    except Exception:
        LOG.exception('Prediction or upload failed')
        # A background-task error cannot change the already returned HTTP 200;
        # keeping the trace in logs is essential to diagnose failed rounds.


@app.get('/health', status_code=200)
async def health():
    return {'health': 'up'}


@app.post('/predict', status_code=200)
async def prediction(payload: EvaluationBody, background_tasks: BackgroundTasks):
    background_tasks.add_task(start_prediction,
                              payload.testdata_download_endpoint,
                              payload.prediction_upload_endpoint)
    return {'status': 'prediction started'}
