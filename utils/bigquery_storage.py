
from pandas_gbq import to_gbq
import logging

def store_to_bigquery(df, table_name, project_id):
    try:
        to_gbq(df, destination_table=table_name,
               project_id=project_id,
               if_exists='replace')
        logging.info(f"Uploaded {table_name} to BigQuery")
    except Exception as e:
        logging.error(f"BigQuery upload failed: {str(e)}")
