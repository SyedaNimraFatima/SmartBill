import matplotlib
matplotlib.use('Agg')  # Forces Matplotlib to use a non-GUI backend

import plotly.utils  # Required for JSON conversion

import pandas as pd
import matplotlib.pyplot as plt
from django.db import connection
from io import BytesIO
import base64

import pandas as pd
import plotly.graph_objects as go
import json

#------------------------DONUT CHART FOR PRODUCTS---------------------------
def fetch_insights_data():
    sql_query = """
        SELECT
            payment_mode,
            COUNT(referemce_number) AS no_of_txn,
            ROUND((COUNT(referemce_number) * 100.0) / SUM(COUNT(referemce_number)) OVER(), 2) AS percentage
        FROM public.paymentTransactions
        GROUP BY payment_mode;
    """

    with connection.cursor() as cursor:
        cursor.execute(sql_query)
        data = cursor.fetchall()

    # Convert to DataFrame
    df = pd.DataFrame(data, columns=['payment_mode', 'no_of_txn', 'percentage'])

    return df

def generate_interactive_pie_chart():
    """Generate an improved interactive donut chart with labels on the right."""
    df = fetch_insights_data()

    if df.empty:
        return json.dumps({})

    fig = go.Figure()

    fig.add_trace(go.Pie(
    labels=df['payment_mode'],
    values=df['percentage'],
    hoverinfo='label+percent+value',
    textinfo='percent',
    textfont_size=18,
    marker=dict(colors=['#537FE7', '#9067C6', '#F39C12', '#E74C3C', '#6A0572', '#1ABC9C']),
    hole=0.5,
    customdata=df['no_of_txn'].astype(str),  # Convert to string explicitly
    hovertemplate="<b>%{label}</b><br>Percentage: %{percent}<br>Transactions: %{customdata}"
))

    fig.update_layout(
        title_text="Products",
        title_x=0.5,
        title_font=dict(size=24, color="#ebe9e6"),
        paper_bgcolor='#2C2F48',
        font=dict(color='white'),
        showlegend=True,
        legend=dict(
            x=1,  # Move legend to the right
            y=0.5,
            font=dict(size=16, color='white')
        )
    )

    return json.dumps(fig, cls=plotly.utils.PlotlyJSONEncoder)

#------------------------CARDS---------------------------
def ibft_card():

    sql_query = """
            SELECT COUNT(referemce_number) AS no_of_txn,SUM(CAST(amount AS NUMERIC)) AS max_amount
            FROM public.paymentTransactions
            WHERE payment_mode = 'IBFT';
    """

    with connection.cursor() as cursor:
        cursor.execute(sql_query)
        result = cursor.fetchone()

    if result:
        return {"payment_mode": result[0], "max_amount": result[1]}
    return None

def coc_card():

    sql_query = """
            SELECT COUNT(referemce_number) AS no_of_txn, SUM(CAST(amount AS NUMERIC)) AS max_amount
            FROM public.paymentTransactions
            WHERE payment_mode = 'COC';
    """

    with connection.cursor() as cursor:
        cursor.execute(sql_query)
        result = cursor.fetchone()

    if result:
        return {"payment_mode": result[0], "max_amount": result[1]}
    return None

def bchq_card():

    sql_query = """
            SELECT COUNT(referemce_number) AS no_of_txn, SUM(CAST(amount AS NUMERIC)) AS max_amount
            FROM public.paymentTransactions
            WHERE payment_mode = 'BCHQ';
    """

    with connection.cursor() as cursor:
        cursor.execute(sql_query)
        result = cursor.fetchone()

    if result:
        return {"payment_mode": result[0], "max_amount": result[1]}
    return None

def chq_outsource_card():

    sql_query = """
            SELECT COUNT(referemce_number) AS no_of_txn, SUM(CAST(amount AS NUMERIC)) AS max_amount
            FROM public.paymentTransactions
            WHERE payment_mode = 'CHEQUE OUTSOURCING';
    """

    with connection.cursor() as cursor:
        cursor.execute(sql_query)
        result = cursor.fetchone()

    if result:
        return {"payment_mode": result[0], "max_amount": result[1]}
    return None

def fetch_leaderboard():

    sql_query = """
        SELECT a.company_code, SUM(CAST(a.amount AS numeric)) AS total_amount
        FROM public.paymentTransactions AS a
        GROUP BY a.company_code
        ORDER BY total_amount DESC
        LIMIT 10
    """

    with connection.cursor() as cursor:
        cursor.execute(sql_query)
        data = cursor.fetchall()

    # Convert to a list of dictionaries
    leaderboard = [{"company": row[0], "total_amount": row[1]} for row in data]

    return leaderboard

#------------------------DAILY TREND (line chart)---------------------------
def fetch_daily_trend():
    """Daily transaction counts per product for the month currently loaded.

    paymentTransactions only ever holds one month (each upload replaces it),
    so the trend chart shows that month day by day. Read-only.
    """
    sql_query = """
        SELECT
            CAST(transaction_date AS date) AS txn_day,
            payment_mode,
            COUNT(referemce_number) AS no_of_txn,
            TO_CHAR(MAX(CAST(publish_date AS date)), 'FMMonth YYYY') AS period
        FROM public.paymentTransactions
        GROUP BY CAST(transaction_date AS date), payment_mode
        ORDER BY txn_day;
    """
    with connection.cursor() as cursor:
        cursor.execute(sql_query)
        rows = cursor.fetchall()

    days = sorted({r[0] for r in rows})
    series = {}
    for day, mode, n, _ in rows:
        series.setdefault(mode, {})[day] = int(n)
    periods = [r[3] for r in rows if r[3]]
    return {
        "period": max(periods) if periods else "",
        "days": [d.isoformat() for d in days],
        "series": {mode: [vals.get(d, 0) for d in days] for mode, vals in series.items()},
    }
