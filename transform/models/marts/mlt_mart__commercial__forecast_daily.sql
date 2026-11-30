{{
  config(
    alias=mlt_mart_table_name('commercial__forecast_daily'),
    tags=['gold', 'lighthouse_ota'],
  )
}}

{#- The Forecast page as it stands today: for each stay date and grid row (hotel total,
    category, segment), the latest snapshot of every column group. -#}

SELECT *
FROM {{ ref('stg_mlt_lighthouse_ota__forecast_v2') }}
QUALIFY ROW_NUMBER() OVER (PARTITION BY stay_date, row_key ORDER BY as_of_date DESC, extracted_at DESC) = 1
