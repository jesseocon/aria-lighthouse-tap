{{
  config(
    alias=mlt_stream_table_name('forecast_v2'),
    tags=['silver', 'lighthouse_ota'],
  )
}}

{{ mlt_stg_latest(
  source('mlt_lighthouse_ota', 'forecast_v2'),
  ['hotel_id', 'as_of_date', 'stay_date', 'row_key'],
  ['extracted_at', '_sdc_batched_at']
) }}
