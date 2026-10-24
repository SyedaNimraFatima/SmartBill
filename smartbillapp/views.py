from django.contrib import messages
import smtplib
from django.contrib.auth import logout
from django.contrib.auth import authenticate, login
from django.urls import reverse
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.http import FileResponse, JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.shortcuts import render, redirect
from openpyxl.styles import Alignment
from django.db import connection, transaction
from datetime import datetime, timedelta
from calendar import month_name
from math import ceil
import pandas as pd
import openpyxl
import json
import os
from django.views.decorators.http import require_GET
from django.template.loader import render_to_string
from .emailPDF import generate_pdf
import io
import zipfile
from django.contrib.auth.decorators import login_required
from .insights import generate_interactive_pie_chart, ibft_card, coc_card, bchq_card, chq_outsource_card, fetch_leaderboard, fetch_daily_trend
from django.contrib.sessions.backends.db import SessionStore
from django.utils.timezone import now
import hashlib
import uuid
import time
from django.conf import settings
from openpyxl import load_workbook
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile

def custom_login_required(view_func):
    """ Custom decorator to check if the user is authenticated via session. """
    def wrapper(request, *args, **kwargs):
        if not request.session.get('is_authenticated', False):
            return redirect('/login/')  # Redirect to login if not authenticated
        return view_func(request, *args, **kwargs)
    return wrapper

#------------------------------------------- Home/Main Page -------------------------------------------
@custom_login_required
def home_view(request):
    # Get query parameters
    status = request.GET.get('status', 'all')
    search_query = request.GET.get('search', '').strip()
    page_number = int(request.GET.get('page', 1))
    page_size = int(request.GET.get('page_size', 15))
    sort_field = request.GET.get('sort', 'company_code')  # Default sort field
    sort_order = request.GET.get('order', 'asc').lower()  # Default sort order

    # Validate sort_field and sort_order
    valid_sort_fields = ["company_code", "payment_mode", "sum_amount", "no_of_txn", "rate", "commission", "fed_rates", "fed_amount", "total"]
    sort_field = sort_field if sort_field in valid_sort_fields else "company_code"
    sort_order = "ASC" if sort_order == "asc" else "DESC"

    # Base SQL query with new logic for commission, fed_amount, and total
    query = """
SELECT
    a.company_code,
    a.payment_mode,
    ROUND(SUM(CAST(a.amount AS numeric)), 2) AS sum_amount,
    COUNT(a.referemce_number) AS no_of_txn,
    COALESCE(b.charges_per_transaction, b.charges_percentage, b.condition_1_charge, b.condition_2_charge) AS rate,

    /* ---------------------- Commission Calculation ---------------------- */
    ROUND(SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            )

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric)
                    ELSE 0
                END
        END
    ), 2) AS commission,

    c.fed_rates,

    /* ------------------------- FED Calculation ------------------------- */
    ROUND(SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    ELSE 0
                END
        END
    ), 2) AS fed_amount,

    /* ---------------------- Total = Commission + FED Amount ---------------------- */
    ROUND(SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN
                CAST(b.charges_per_transaction AS numeric)
                + (CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric))

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN
                LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                )
                + LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_1_charge AS numeric)
                        + (CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_2_charge AS numeric)
                        + (CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    ELSE 0
                END
        END
    ), 2) AS total_amount

FROM public.paymentTransactions AS a
LEFT JOIN paymentcompanydetails AS b
    ON a.company_code = b.co_code
    AND a.payment_mode = b.products
LEFT JOIN public.branchdetails AS c
    ON b.branch_code = c.branchcode
    """

    # Add filters for status
    if status == "all":
        pass
    elif status == "Published by Customer":
        query += " WHERE a.status = 'Published by Customer'"
    elif status == "Reject By Publisher":
        query += " WHERE a.status = 'Reject By Publisher'"

    # Add filters for search query
    if search_query:
        if "WHERE" not in query:
            query += " WHERE "
        else:
            query += " AND "

        query += """
        (
            a.company_code ILIKE %s OR
            a.payment_mode ILIKE %s OR
            COALESCE(b.charges_per_transaction::text, b.charges_percentage::text, b.condition_1_charge::text, b.condition_2_charge::text) ILIKE %s OR
            c.fed_rates::text ILIKE %s
        )
        """

    # Add group by and sort
    query += f"""
GROUP BY a.company_code, a.payment_mode, c.fed_rates, b.fixed_or_not_fixed,
         b.rate_type, b.charges_per_transaction, b.charges_percentage,
         b.condition_1_amount, b.condition_1_charge, b.condition_2_charge
            ORDER BY {sort_field} {sort_order}
    """

    # Add pagination
    offset = (page_number - 1) * page_size
    limit_query = query + " LIMIT %s OFFSET %s"

    # Count query
    count_query = f"""
    SELECT COUNT(*) FROM ({query}) AS subquery
    """

    # Execute queries
    with connection.cursor() as cursor:
    # Execute the count query to get total_items
        if search_query:
            search_param = f"%{search_query}%"
            cursor.execute(count_query, [search_param] * 4)
        else:
            cursor.execute(count_query)

        result = cursor.fetchone()
        total_items = result[0] if result and len(result) > 0 else 0

        # Execute the paginated query only if there are items
        if total_items > 0:
            if search_query:
                cursor.execute(limit_query, [search_param] * 4 + [page_size, offset])
            else:
                cursor.execute(limit_query, [page_size, offset])
            rows = cursor.fetchall()
        else:
            rows = []

    # Define columns for transactions
    columns = [
        "company_code", "payment_mode", "sum_amount", "no_of_txn",
        "rate", "commission", "fed_rates", "fed_amount", "total_amount"
    ]

    # Map rows to dictionaries
    transactions = [dict(zip(columns, row)) for row in rows] if rows else []

    # Calculate pagination metadata
    total_pages = ceil(total_items / page_size) if total_items > 0 else 1
    start_index = offset + 1 if total_items > 0 else 0
    end_index = min(offset + page_size, total_items) if total_items > 0 else 0

    # Render the template with context
    return render(request, 'main.html', {
        'transactions': transactions,
        'total_items': total_items,
        'page_number': page_number,
        'page_size': page_size,
        'total_pages': total_pages,
        'start_index': start_index,
        'end_index': end_index,
        'search_query': search_query,
        'selected_status': status,
        'sort_field': sort_field,
        'sort_order': sort_order.lower(),
    })
#------------------------------------------- Upload Excel Transaction of the Month -------------------------------------------

@csrf_exempt
def upload_file_view(request):
    if request.method == 'POST' and request.FILES.get('file'):
        uploaded_file = request.FILES['file']

        if not uploaded_file.name.endswith(('.xlsx')):
            return JsonResponse({'error': 'Invalid file format. Please upload a file in .xlsx format.'}, status=400)

        try:
            total_rows = 0
            processed_rows = 0

            # Read the Excel file into a DataFrame
            df = pd.read_excel(uploaded_file)

            # Remove blank rows where all columns are empty
            df = df.dropna(how='all')

            # Drop duplicates based on all columns to ensure we don't process the same row multiple times
            df = df.drop_duplicates()

            total_rows = len(df)

            # Normalize column names
            df.columns = df.columns.str.strip().str.lower().str.replace(' ', '_')

            # Define required columns
            required_columns = {
                'company_code': 'company_code',
                'company_name': 'company_name',
                'payment_mode': 'payment_mode',
                'product_code': 'product_code',
                'product_name': 'product_name',
                'amount': 'amount',
                'status': 'status',
                'transaction_date': 'transaction_date',
                'debit_account': 'debit_account',
                'referemce_number': 'referemce_number',
                'publish_date': 'publish_date'
            }

            missing_columns = [col for col in required_columns if col not in df.columns]
            if missing_columns:
                return JsonResponse({
                    'error': f'Missing required columns: {", ".join(missing_columns)}'
                }, status=400)

            # Filter and rename columns
            df = df.rename(columns=required_columns)
            df = df[list(required_columns.values())]

            # Preprocess the data
            df = df[~df['payment_mode'].isin(['RTGS', 'IFT'])]
            df['payment_mode'] = df['payment_mode'].replace({
                'PO': 'BCHQ',
                'CASH': 'COC',
                'CHEQU': 'CHEQUE OUTSOURCING',
                'CHEQUE': 'CHEQUE OUTSOURCING'
            })

            # Check for missing records in paymentcompanydetails
            with connection.cursor() as cursor:
                cursor.execute("SELECT co_code, products FROM paymentcompanydetails")
                company_details = cursor.fetchall()

            valid_combinations = {(row[0], row[1]) for row in company_details}
            missing_records = df[
                ~df[['company_code', 'payment_mode']].apply(tuple, axis=1).isin(valid_combinations)
            ]

            if not missing_records.empty:
                # Create directory if it doesn't exist
                output_dir = "media/missing_files"
                os.makedirs(output_dir, exist_ok=True)

                # Generate Excel file for missing records
                missing_file_path = os.path.join(output_dir, 'missing_records.xlsx')
                missing_records.to_excel(missing_file_path, index=False)
                return JsonResponse({
                    'error': 'Some companies or payment modes are missing in paymentcompanydetails.',
                    'missing_records_file': f'/media/missing_files/{os.path.basename(missing_file_path)}'
                }, status=400)

            if total_rows == 0:
                return JsonResponse({'error': 'No valid data found in file'}, status=400)

            # Truncate and insert in a transaction to ensure atomicity
            with transaction.atomic():
                with connection.cursor() as cursor:
                    # Truncate the table
                    cursor.execute("TRUNCATE TABLE paymentTransactions RESTART IDENTITY CASCADE;")

                    # Use executemany instead of row-by-row insertion for better performance
                    values = [
                        (
                            row['company_code'], row['company_name'], row['payment_mode'],
                            row['product_code'], row['product_name'], row['amount'],
                            row['status'], row['transaction_date'], row['debit_account'],
                            row['referemce_number'], row['publish_date']
                        )
                        for _, row in df.iterrows()
                    ]

                    cursor.executemany("""
                        INSERT INTO paymentTransactions (
                            company_code, company_name, payment_mode, product_code,
                            product_name, amount, status, transaction_date,
                            debit_account, referemce_number, publish_date
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """, values)

                    processed_rows = len(values)

            # ML layer: keep a copy of this month for forecasting/segmentation
            # (the table above is truncated on every upload). Runs in the
            # background and never affects the upload result.
            from .ml_views import snapshot_upload_for_ml
            snapshot_upload_for_ml(df)

            return JsonResponse({
                'message': 'File uploaded and processed successfully',
                'total_rows': total_rows,
                'processed_rows': processed_rows
            }, status=200)

        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)

    return JsonResponse({'error': 'Invalid request'}, status=400)

#------------------------------------------- Throw an error on Missing companies ---------------------------------------------
@require_GET
def download_missing_records(request):
    file_path = request.GET.get('file')

    # Debugging logs
    print(f"Requested file path: {file_path}")

    if not file_path:
        return JsonResponse({'error': 'No file specified'}, status=400)

    # Sanitize the file path
    base_dir = 'media/missing_files'  # Update this to your actual directory
    sanitized_file_path = os.path.join(base_dir, os.path.basename(file_path))
    print(f"Sanitized file path: {sanitized_file_path}")

    # Check file existence
    if not os.path.exists(sanitized_file_path):
        print("File does not exist")
        return JsonResponse({'error': 'File not found'}, status=404)

    try:
        response = FileResponse(
            open(sanitized_file_path, 'rb'),
            as_attachment=True,
            filename='missing_records.xlsx'
        )
        # Prevent caching
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response['Pragma'] = 'no-cache'
        response['Expires'] = '0'
        return response
    except Exception as e:
        print(f"Error while serving file: {e}")
        return JsonResponse({'error': str(e)}, status=500)

#------------------------------------------- Download Calculated Bulk Transactions of the Month ------------------------------
def bulk_export_view(request):
    try:
        # Query to fetch the required data
        query = """
                SELECT
    a.company_code,
    a.payment_mode,
    SUM(CAST(a.amount AS numeric)) AS sum_amount,
    COUNT(a.referemce_number) AS no_of_txn,
    COALESCE(b.charges_per_transaction, b.charges_percentage, b.condition_1_charge, b.condition_2_charge) AS rate,

    /* ---------------------- Commission Calculation ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            )

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric)
                    ELSE 0
                END
        END
    ) AS commission,

    c.fed_rates,

    /* ------------------------- FED Calculation ------------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    ELSE 0
                END
        END
    ) AS fed_amount,

    /* ---------------------- Total = Commission + FED Amount ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN
                CAST(b.charges_per_transaction AS numeric)
                + (CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric))

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN
                LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                )
                + LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_1_charge AS numeric)
                        + (CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_2_charge AS numeric)
                        + (CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    ELSE 0
                END
        END
    ) AS total_amount

FROM public.paymentTransactions AS a
LEFT JOIN paymentcompanydetails AS b
    ON a.company_code = b.co_code
    AND a.payment_mode = b.products
LEFT JOIN public.branchdetails AS c
    ON b.branch_code = c.branchcode
GROUP BY a.company_code, a.payment_mode, c.fed_rates, b.fixed_or_not_fixed,
         b.rate_type, b.charges_per_transaction, b.charges_percentage,
         b.condition_1_amount, b.condition_1_charge, b.condition_2_charge;
        """

        # Execute the query
        with connection.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()

        # Define column names
        columns = [
            "company_code", "payment_mode", "sum_amount", "no_of_txn",
            "rate", "commission", "fed_rates", "fed_amount", "total_amount"
        ]

        # Create a DataFrame
        df = pd.DataFrame(rows, columns=columns)

        # Ensure numeric columns are correctly formatted
        numeric_columns = ["sum_amount", "no_of_txn", "rate", "commission", "fed_rates", "fed_amount", "total_amount"]
        df[numeric_columns] = df[numeric_columns].apply(pd.to_numeric, errors='coerce')

        # Save to an Excel file
        output_dir = "media/Monthly_Transactions_Report"
        os.makedirs(output_dir, exist_ok=True)
        file_path = os.path.join(output_dir, "Monthly_Transactions_Report.xlsx")
        df.to_excel(file_path, index=False, float_format="%.2f")

        # Serve the file as a response
        return FileResponse(open(file_path, 'rb'), as_attachment=True, filename='Monthly_Transactions_Report.xlsx')

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

#------------------------------------------- Settings ------------------------------------------------------------------------
@custom_login_required
def settings_view(request):
    search_query = request.GET.get('search', '').strip()
    page_size = int(request.GET.get('page_size', 15))
    page_number = int(request.GET.get('page', 1))
    filter_type = request.GET.get('filter', 'company_name')

    # Decide which column to sort/filter on
    filter_column = {
        'company_name': 'company_name',
        'company_code': 'co_code',
        'account_number': 'debit_ac_no',
        # If you had an old 'rate' search, map it to something relevant, e.g. 'fixed_or_not_fixed'
        'rate': 'fixed_or_not_fixed'
    }.get(filter_type, 'company_name')

    sort_order = request.GET.get('sort', 'asc')
    sort_direction = 'ASC' if sort_order == 'asc' else 'DESC'

    try:
        with connection.cursor() as cursor:

            # COUNT - simplified query for better compatibility
            search_pattern = f"%{search_query}%"  # Initialize search_pattern for all cases
            if search_query:
                count_query = """
                    SELECT COUNT(*)
                    FROM paymentcompanydetails
                    WHERE
                        company_name ILIKE %s OR
                        co_code ILIKE %s OR
                        branch_code ILIKE %s OR
                        debit_ac_no ILIKE %s OR
                        products ILIKE %s OR
                        fixed_or_not_fixed ILIKE %s
                """
                cursor.execute(count_query, [search_pattern]*6)
            else:
                # No search query - get all records
                count_query = "SELECT COUNT(*) FROM paymentcompanydetails"
                cursor.execute(count_query)
            total_items = cursor.fetchone()[0]

            # FETCH - simplified query for better compatibility
            if search_query:
                query = f"""
                    SELECT
                        co_code,
                        company_name,
                        address_line_1,
                        address_line_2,
                        branch_code,
                        debit_ac_no,
                        credit_ac_no,
                        pkr_ac_no,
                        products,
                        fixed_or_not_fixed,
                        rate_type,
                        charges_per_transaction,
                        charges_percentage,
                        condition_1_operator,
                        condition_1_amount,
                        condition_1_charge,
                        condition_2_operator,
                        condition_2_amount,
                        condition_2_charge
                    FROM paymentcompanydetails
                    WHERE
                        company_name ILIKE %s OR
                        co_code ILIKE %s OR
                        branch_code ILIKE %s OR
                        debit_ac_no ILIKE %s OR
                        products ILIKE %s OR
                        fixed_or_not_fixed ILIKE %s
                    ORDER BY {filter_column} {sort_direction}
                    LIMIT %s OFFSET %s
                """
                offset = (page_number - 1) * page_size
                print(f"Executing search query with pattern: '{search_pattern}', page_size: {page_size}, offset: {offset}")
                cursor.execute(query, [search_pattern]*6 + [page_size, offset])
            else:
                # No search query - get all records
                query = f"""
                    SELECT
                        co_code,
                        company_name,
                        address_line_1,
                        address_line_2,
                        branch_code,
                        debit_ac_no,
                        credit_ac_no,
                        pkr_ac_no,
                        products,
                        fixed_or_not_fixed,
                        rate_type,
                        charges_per_transaction,
                        charges_percentage,
                        condition_1_operator,
                        condition_1_amount,
                        condition_1_charge,
                        condition_2_operator,
                        condition_2_amount,
                        condition_2_charge
                    FROM paymentcompanydetails
                    ORDER BY {filter_column} {sort_direction}
                    LIMIT %s OFFSET %s
                """
                offset = (page_number - 1) * page_size
                print(f"Executing full query (no search), page_size: {page_size}, offset: {offset}")
                cursor.execute(query, [page_size, offset])
            rows = cursor.fetchall()
            print(f"Query returned {len(rows)} rows")
            print(f"Total items from count query: {total_items}")

            companies_data = []
            for row in rows:
                # row indices
                #  0 co_code
                #  1 company_name
                #  2 address_line_1
                #  3 address_line_2
                #  4 branch_code
                #  5 debit_ac_no
                #  6 credit_ac_no
                #  7 pkr_ac_no
                #  8 products
                #  9 fixed_or_not_fixed
                # 10 rate_type
                # 11 charges_per_transaction
                # 12 charges_percentage
                # 13 condition_1_operator
                # 14 condition_1_amount
                # 15 condition_1_charge
                # 16 condition_2_operator
                # 17 condition_2_amount
                # 18 condition_2_charge

                co_code = row[0]
                company_name = row[1]
                address_line_1 = row[2]
                address_line_2 = row[3]
                branch_code = row[4]
                debit_ac_no = row[5]
                credit_ac_no = row[6]
                pkr_ac_no = row[7]
                products = row[8]
                fixed_or_not_fixed = row[9]
                rate_type = row[10]
                charges_per_transaction = row[11]
                charges_percentage = row[12]
                condition_1_operator = row[13]
                condition_1_amount = row[14]
                condition_1_charge = row[15]
                condition_2_operator = row[16]
                condition_2_amount = row[17]
                condition_2_charge = row[18]

                formatted_rate = format_rate(
                    fixed_or_not_fixed, rate_type,
                    charges_per_transaction, charges_percentage,
                    condition_1_operator, condition_1_amount, condition_1_charge,
                    condition_2_operator, condition_2_amount, condition_2_charge
                )

                companies_data.append({
                    'company_code': co_code,
                    'company_name': company_name,
                    'address_line_1': address_line_1,
                    'address_line_2': address_line_2,
                    'branch_code': branch_code,
                    'debit_ac_no': debit_ac_no,
                    'credit_ac_no': credit_ac_no,
                    'pkr_ac_no': pkr_ac_no,
                    'products': products,
                    'fixed_or_not_fixed': fixed_or_not_fixed,
                    'rate_type': rate_type,
                    # The "human-readable" rate string:
                    'rate': formatted_rate,
                    # You can also pass raw columns if needed for the Update Modal:
                    'charges_per_transaction': charges_per_transaction,
                    'charges_percentage': charges_percentage,
                    'condition_1_operator': condition_1_operator,
                    'condition_1_amount': condition_1_amount,
                    'condition_1_charge': condition_1_charge,
                    'condition_2_operator': condition_2_operator,
                    'condition_2_amount': condition_2_amount,
                    'condition_2_charge': condition_2_charge,
                })

    except Exception as e:
        print(f"Database Error in settings_view: {e}")
        print(f"Search query: '{search_query}'")
        print(f"Search pattern: '{search_pattern}'")
        print(f"Page size: {page_size}, Page number: {page_number}")
        companies_data = []
        total_items = 0

    # Pagination
    start_index = (page_number - 1) * page_size + 1 if total_items > 0 else 0
    end_index = min(page_number * page_size, total_items)
    total_pages = ceil(total_items / page_size) if total_items > 0 else 1

    return render(request, 'settings.html', {
        'companies': companies_data,
        'total_items': total_items,
        'page_number': page_number,
        'page_size': page_size,
        'total_pages': total_pages,
        'start_index': start_index,
        'end_index': end_index,
        'search_query': search_query,
        'filter_type': filter_type,
        'sort_order': sort_order
    })

#------------------------------------------- Add Company ---------------------------------------------------------------------
def add_company_view(request):
    if request.method == 'POST':
        try:
            # Parse JSON data if request type is JSON
            if request.content_type == 'application/json':
                data = json.loads(request.body)
            else:
                data = request.POST

            # Extracting Fields
            company_name = data.get('company_name')
            company_code = data.get('company_code')
            address_line_1 = data.get('address_line_1')
            address_line_2 = data.get('address_line_2', '')  # Default empty if null
            branch_code = data.get('branch_code')
            debit_ac_no = data.get('debit_account_number')
            credit_ac_no = data.get('credit_account_number')
            pkr_ac_no = data.get('pkr_account_number')
            products = data.get('products', '').split(',')  # Convert products to list
            fixed_or_not_fixed = data.get('fixed_or_not_fixed')
            rate_type = data.get('rate_type')

            # Rate-related fields
            charges_per_transaction = data.get('charges_per_transaction')
            charges_percentage = data.get('charges_percentage')
            condition_1_operator = data.get('condition_1_operator')
            condition_1_amount = data.get('condition_1_amount')
            condition_1_charge = data.get('condition_1_charge')
            condition_2_operator = data.get('condition_2_operator')
            condition_2_amount = data.get('condition_2_amount')
            condition_2_charge = data.get('condition_2_charge')

            # Convert Address for comparison
            full_address = f"{address_line_1} {address_line_2}".strip()

            # Validate Required Fields
            if not all([company_name, company_code, address_line_1, branch_code, debit_ac_no, credit_ac_no, pkr_ac_no, products, fixed_or_not_fixed]):
                return JsonResponse({"error": "All required fields must be filled."}, status=400)

            # Check if Branch Code Exists
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM public.branchdetails WHERE branchcode = %s", [branch_code])
                branch_exists = cursor.fetchone()[0]

            if not branch_exists:
                return JsonResponse({"error": "The provided branch code does not exist."}, status=400)

            # Fetch Existing Companies for Validation
            with connection.cursor() as cursor:
                cursor.execute("SELECT co_code, company_name, address_line_1, address_line_2, branch_code, debit_ac_no, credit_ac_no, pkr_ac_no, products FROM paymentcompanydetails WHERE co_code = %s", [company_code])
                existing_companies = cursor.fetchall()

            # Ensure product names are unique within the same company
            existing_products = set()
            for company in existing_companies:
                existing_products.update(company[8].split(','))

            if any(product in existing_products for product in products):
                return JsonResponse({"error": "Duplicate products are not allowed for the same company."}, status=400)

            # Ensure branch code remains the same for a co_code
            for company in existing_companies:
                if company[4] != branch_code:
                    return JsonResponse({"error": "A different branch code is already assigned to this company."}, status=400)

            # Ensure debit account number remains the same for a co_code
            for company in existing_companies:
                if company[5] != debit_ac_no:
                    return JsonResponse({"error": "A different debit account number is already assigned to this company."}, status=400)

            # Validate Credit Account Number based on Product Type
            valid_credit_accounts = {
                'IBFT': 'PL55597',
                'BCHQ': 'PL52032',
                'COC': 'PL52032',
                'CHEQUE OUTSOURCING': 'PL52032'
            }

            for product in products:
                if product in valid_credit_accounts and credit_ac_no != valid_credit_accounts[product]:
                    return JsonResponse({"error": f"For product '{product}', the Credit Account must be '{valid_credit_accounts[product]}', but received '{credit_ac_no}'."}, status=400)

            # Validate PKR Account Number Format
            expected_pkr_ac_no = f"PKR17237{branch_code.zfill(4)}"
            if pkr_ac_no != expected_pkr_ac_no:
                return JsonResponse({"error": f"Invalid PKR Account Number. It should be '{expected_pkr_ac_no}'."}, status=400)

            # Validate Rate Fields
            def to_float_or_none(value):
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return None

            charges_per_transaction = to_float_or_none(charges_per_transaction)
            charges_percentage = to_float_or_none(charges_percentage)
            condition_1_amount = to_float_or_none(condition_1_amount)
            condition_1_charge = to_float_or_none(condition_1_charge)
            condition_2_amount = to_float_or_none(condition_2_amount)
            condition_2_charge = to_float_or_none(condition_2_charge)

            if fixed_or_not_fixed == 'fixed':
                if rate_type == 'per_transaction_or_percentage' and (charges_per_transaction is None or charges_percentage is None):
                    return JsonResponse({"error": "Charges per transaction and percentage are required for this rate type."}, status=400)

                elif rate_type == 'throughput_conditions':
                    if not all([condition_1_operator, condition_1_amount, condition_1_charge, condition_2_operator, condition_2_amount, condition_2_charge]):
                        return JsonResponse({"error": "All throughput condition fields are required."}, status=400)

            elif fixed_or_not_fixed == 'not_fixed':
                dynamic_rate = data.get('dynamic_rate')
                if not dynamic_rate:
                    return JsonResponse({"error": "Dynamic rate is required for 'not_fixed' type."}, status=400)

                # Ensure no fixed rate or condition fields are passed
                if any([charges_per_transaction, charges_percentage, condition_1_operator, condition_1_amount, condition_1_charge, condition_2_operator, condition_2_amount, condition_2_charge]):
                    return JsonResponse({"error": "Fixed rate or condition fields should not be provided for 'not_fixed' type."}, status=400)

                try:
                    charges_per_transaction = float(dynamic_rate)
                except ValueError:
                    return JsonResponse({"error": "Invalid numeric value for dynamic_rate."}, status=400)

            # Set condition fields to None if not required
            if fixed_or_not_fixed == 'fixed' and rate_type == 'throughput_conditions':
                condition_1_operator_value = condition_1_operator
                condition_1_amount_value = condition_1_amount
                condition_1_charge_value = condition_1_charge
                condition_2_operator_value = condition_2_operator
                condition_2_amount_value = condition_2_amount
                condition_2_charge_value = condition_2_charge
            else:
                condition_1_operator_value = None
                condition_1_amount_value = None
                condition_1_charge_value = None
                condition_2_operator_value = None
                condition_2_amount_value = None
                condition_2_charge_value = None

            # Ensure rate_type is set correctly
            if fixed_or_not_fixed == 'not_fixed':
                rate_type = 'dynamic'

            # Insert Data if Valid
            with connection.cursor() as cursor:
                insert_query = """
                    INSERT INTO paymentcompanydetails (
                        co_code, company_name, address_line_1, address_line_2,
                        branch_code, debit_ac_no, credit_ac_no, pkr_ac_no, products,
                        fixed_or_not_fixed, rate_type, charges_per_transaction, charges_percentage,
                        condition_1_operator, condition_1_amount, condition_1_charge,
                        condition_2_operator, condition_2_amount, condition_2_charge
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """
                cursor.execute(insert_query, [
                    company_code, company_name, address_line_1, address_line_2,
                    branch_code, debit_ac_no, credit_ac_no, pkr_ac_no, ','.join(products),
                    fixed_or_not_fixed, rate_type, charges_per_transaction, charges_percentage,
                    condition_1_operator_value, condition_1_amount_value, condition_1_charge_value,
                    condition_2_operator_value, condition_2_amount_value, condition_2_charge_value
                ])
                connection.commit()

            return JsonResponse({"message": "Company successfully added!", "status": "success"})

        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid request format. Could not parse JSON."}, status=400)
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

    return render(request, 'settings.html')
#------------------------------------------- Add Update Delete Branches ------------------------------------------------------
def add_branch_view(request):
    if request.method == 'POST':
        try:
            # Parse JSON data if request is JSON
            if request.content_type == 'application/json':
                data = json.loads(request.body)
            else:
                data = request.POST

            # Extract form fields
            branch_code = data.get('branchcode')
            branch_name = data.get('branchname')
            region = data.get('region')
            province = data.get('province')
            commission_rate = data.get('commission_rate')
            fed_rates = data.get('fed_rates')

            # Validate required fields
            if not all([branch_code, branch_name, region, province, commission_rate, fed_rates]):
                return JsonResponse({"error": "All fields are required."}, status=400)

            # Check for duplicate branch code
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM branchdetails WHERE branchcode = %s", [branch_code])
                if cursor.fetchone()[0] > 0:
                    return JsonResponse({"error": "Branch code already exists."}, status=400)

            # Insert into the database
            with connection.cursor() as cursor:
                insert_query = """
                    INSERT INTO branchdetails (branchcode, branchname, region, province, commission_rate, fed_rates)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """
                cursor.execute(insert_query, [branch_code, branch_name, region, province, commission_rate, fed_rates])
                connection.commit()

            return JsonResponse({"message": "Branch successfully added!"})

        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON format."}, status=400)
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse({"error": "Invalid request method."}, status=405)

# Get All Branches
def get_branches(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT branchcode, branchname, region, province, commission_rate, fed_rates FROM branchdetails")
        branches = [
            dict(zip([desc[0] for desc in cursor.description], row))
            for row in cursor.fetchall()
        ]
    return JsonResponse(branches, safe=False)

# Fetch Branch Details for Edit Modal
def get_branch(request, branchcode):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT branchcode, branchname, region, province, commission_rate, fed_rates
            FROM branchdetails
            WHERE branchcode = %s
        """, [branchcode])
        row = cursor.fetchone()

    if row:
        columns = ['branchcode', 'branchname', 'region', 'province', 'commission_rate', 'fed_rates']
        branch_data = dict(zip(columns, row))
        return JsonResponse({'success': True, 'branch': branch_data})
    else:
        return JsonResponse({'success': False, 'error': 'Branch not found.'})

from django.db import IntegrityError

# Update Branch
def update_branch(request, branchcode):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)

            # Check for duplicate branch name (or other fields)
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT COUNT(*) FROM branchdetails
                    WHERE branchname = %s AND branchcode != %s
                """, [data['branchname'], branchcode])
                duplicate_count = cursor.fetchone()[0]

            if duplicate_count > 0:
                return JsonResponse({"success": False, "error": "Branch name already exists!"})

            # Update if no duplicates
            with connection.cursor() as cursor:
                cursor.execute("""
                    UPDATE branchdetails
                    SET branchname = %s, region = %s, province = %s, commission_rate = %s, fed_rates = %s
                    WHERE branchcode = %s
                """, [data['branchname'], data['region'], data['province'], data['commission_rate'], data['fed_rates'], branchcode])

            return JsonResponse({"success": True, "message": "Branch updated successfully!"})

        except IntegrityError:
            return JsonResponse({"success": False, "error": "Database error occurred!"})

        except json.JSONDecodeError:
            return JsonResponse({"success": False, "error": "Invalid JSON data!"})

    return JsonResponse({"success": False, "error": "Invalid request method!"})

# Delete Branch
def delete_branch(request, branchcode):
    if request.method == 'DELETE':
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM branchdetails WHERE branchcode = %s", [branchcode])
        return JsonResponse({"message": "Branch deleted successfully!"})

@custom_login_required
def view_branches(request):
    search_query = request.GET.get('search', '')
    page_number = request.GET.get('page', 1)
    page_size = int(request.GET.get('page_size', 15))

    # Ensure numeric sorting by casting branchcode as an integer
    query = """
        SELECT branchcode, branchname, region, province, commission_rate, fed_rates
        FROM branchdetails
        WHERE
            branchname LIKE %s OR
            branchcode LIKE %s OR
            region LIKE %s OR
            province LIKE %s OR
            CAST(commission_rate AS CHAR) LIKE %s OR
            CAST(fed_rates AS CHAR) LIKE %s
        ORDER BY branchcode::integer ASC
    """
    search_pattern = f"%{search_query}%"

    with connection.cursor() as cursor:
        cursor.execute(query, [search_pattern] * 6)
        branches = [
            dict(zip([col[0] for col in cursor.description], row))
            for row in cursor.fetchall()
        ]

    # Paginate results
    paginator = Paginator(branches, page_size)
    try:
        page_obj = paginator.get_page(page_number)
    except PageNotAnInteger:
        page_obj = paginator.get_page(1)
    except EmptyPage:
        page_obj = paginator.get_page(paginator.num_pages)

    context = {
        'branches': page_obj,
        'page_number': page_obj.number,
        'total_pages': paginator.num_pages,
        'page_size': page_size,
        'search_query': search_query,
    }

    return render(request, 'branch.html', context)
#------------------------------------------- Update Company ------------------------------------------------------------------
@csrf_exempt
def update_company_view(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body.decode('utf-8'))

            # Basic Fields
            co_code = data.get('company_code')
            company_name = data.get('company_name')
            address_line_1 = data.get('address_line_1')
            address_line_2 = data.get('address_line_2')
            branch_code = data.get('branch_code')
            debit_ac_no = data.get('debit_account_number')
            credit_ac_no = data.get('credit_account_number')
            pkr_ac_no = data.get('pkr_account_number')
            products = data.get('products')

            # Rate-Related
            fixed_or_not_fixed = data.get('fixed_or_not_fixed')

            # Handle rate structure fields based on fixed_or_not_fixed
            rate_type = None
            charges_per_transaction = None
            charges_percentage = None
            condition_1_operator = None
            condition_1_amount = None
            condition_1_charge = None
            condition_2_operator = None
            condition_2_amount = None
            condition_2_charge = None

            if fixed_or_not_fixed == 'fixed':
                rate_type = data.get('rate_type')

                if rate_type == 'per_transaction_or_percentage':
                    charges_per_transaction = data.get('charges_per_transaction')
                    charges_percentage = data.get('charges_percentage')
                elif rate_type == 'throughput_conditions':
                    condition_1_operator = data.get('condition_1_operator')
                    condition_1_amount = data.get('condition_1_amount')
                    condition_1_charge = data.get('condition_1_charge')
                    condition_2_operator = data.get('condition_2_operator')
                    condition_2_amount = data.get('condition_2_amount')
                    condition_2_charge = data.get('condition_2_charge')
            elif fixed_or_not_fixed == 'not_fixed':
                charges_per_transaction = data.get('dynamic_rate')  # Map dynamic_rate correctly
                rate_type = "dynamic"  # Set rate_type explicitly

            # Validation: Required fields
            required_fields = [
                co_code, company_name, branch_code, debit_ac_no,
                pkr_ac_no, products, fixed_or_not_fixed
            ]
            if not all(required_fields):
                return JsonResponse({"error": "Some required fields are missing."}, status=400)

            # Allowed product names validation
            allowed_products = ["COC", "BCHQ", "IBFT", "CHEQUE OUTSOURCING"]
            if products not in allowed_products:
                return JsonResponse({"error": f"Invalid product name. Allowed values: {', '.join(allowed_products)}"}, status=400)

            # Auto-populate or validate Credit Account
            if products in ["COC", "BCHQ", "CHEQUE OUTSOURCING"]:
                if credit_ac_no and credit_ac_no != "PL52032":
                    return JsonResponse({"error": f"Credit account for {products} must be 'PL52032'."}, status=400)
                credit_ac_no = "PL52032"  # Auto-assign if not provided
            elif products == "IBFT":
                if credit_ac_no and credit_ac_no != "PL55597":
                    return JsonResponse({"error": "Credit account for IBFT must be 'PL55597'."}, status=400)
                credit_ac_no = "PL55597"  # Auto-assign if not provided

            # Perform the UPDATE based on co_code, products, and branch_code
            with connection.cursor() as cursor:
                update_query = """
                    UPDATE paymentcompanydetails
                    SET
                        company_name = %s,
                        address_line_1 = %s,
                        address_line_2 = %s,
                        branch_code = %s,
                        debit_ac_no = %s,
                        credit_ac_no = %s,
                        pkr_ac_no = %s,
                        fixed_or_not_fixed = %s,
                        rate_type = %s,
                        charges_per_transaction = %s,
                        charges_percentage = %s,
                        condition_1_operator = %s,
                        condition_1_amount = %s,
                        condition_1_charge = %s,
                        condition_2_operator = %s,
                        condition_2_amount = %s,
                        condition_2_charge = %s
                    WHERE co_code = %s AND products = %s AND branch_code = %s
                """
                cursor.execute(update_query, [
                    company_name, address_line_1, address_line_2, branch_code, debit_ac_no,
                    credit_ac_no, pkr_ac_no, fixed_or_not_fixed, rate_type,
                    charges_per_transaction, charges_percentage,
                    condition_1_operator, condition_1_amount, condition_1_charge,
                    condition_2_operator, condition_2_amount, condition_2_charge,
                    co_code, products, branch_code  # Removed dynamic_rate
                ])

                if cursor.rowcount == 0:
                    return JsonResponse({"error": f"Branch code must be same."}, status=404)

            return JsonResponse({"message": "Company details successfully updated!"}, status=200)

        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON data."}, status=400)
        except Exception as e:
            print(f"[Error in update_company_view] {e}")
            return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse({"error": "Invalid request method."}, status=405)
#------------------------------------------- Delete Company ------------------------------------------------------------------
def delete_company_view(request):
    if request.method == 'POST':
        # Retrieve necessary fields from form data
        company_code = request.POST.get('co_code')
        products = request.POST.get('products')
        fixed_or_not_fixed = request.POST.get('fixed_or_not_fixed')  # This replaces 'rate'
        rate_type = request.POST.get('rate_type')  # Replacing direct rate

        if not all([company_code, products, fixed_or_not_fixed, rate_type]):
            messages.error(request, 'Company Code, Products, Fixed or Not Fixed, and Rate Type are required to delete a company.')
            return redirect('settings')

        try:
            with connection.cursor() as cursor:
                # Check if the company exists with the new rate structure
                cursor.execute(
                    """
                    SELECT * FROM paymentcompanydetails
                    WHERE co_code = %s AND products = %s
                    AND fixed_or_not_fixed = %s AND rate_type = %s
                    """,
                    [company_code, products, fixed_or_not_fixed, rate_type]
                )
                company = cursor.fetchone()

                if not company:
                    messages.error(request, f'No company found with Code: {company_code}, Products: {products}, Type: {fixed_or_not_fixed}, Rate: {rate_type}')
                    return redirect('settings')

                # Delete the company
                cursor.execute(
                    """
                    DELETE FROM paymentcompanydetails
                    WHERE co_code = %s AND products = %s
                    AND fixed_or_not_fixed = %s AND rate_type = %s
                    """,
                    [company_code, products, fixed_or_not_fixed, rate_type]
                )
                connection.commit()

            messages.success(request, 'Company deleted successfully.')
            return redirect('settings')

        except Exception as e:
            print(f"Error: {e}")  # Log error for debugging
            messages.error(request, 'An error occurred while deleting the company.')
            return redirect('settings')

    return redirect('settings')  # Redirect if not a POST request

@csrf_exempt
def bulk_import_companies(request):
    if request.method == 'POST' and request.FILES.get('file'):
        uploaded_file = request.FILES['file']
        file_name = uploaded_file.name
        file_extension = os.path.splitext(file_name)[1].lower()

        # Validate file format (only Excel)
        if file_extension not in ['.xlsx', '.xls']:
            return JsonResponse({'error': 'Invalid file format. Please upload an Excel file.'}, status=400)

        try:
            # Save the file temporarily
            temp_file_path = default_storage.save(f"temp/{file_name}", ContentFile(uploaded_file.read()))
            temp_file_full_path = os.path.join(default_storage.location, temp_file_path)

            # Read Excel file into a DataFrame
            df = pd.read_excel(temp_file_full_path, dtype=str)

            # Check for missing headers
            required_columns = [
                'co_code', 'company_name', 'address_line_1', 'address_line_2', 'branch_code', 'debit_ac_no',
                'credit_ac_no', 'pkr_ac_no', 'products', 'fixed_or_not_fixed', 'rate_type', 'charges_per_transaction',
                'charges_percentage', 'condition_1_operator', 'condition_1_amount', 'condition_1_charge',
                'condition_2_operator', 'condition_2_amount', 'condition_2_charge'
            ]

            missing_columns = [col for col in required_columns if col not in df.columns]
            if missing_columns:
                return JsonResponse({'error': f'Missing required columns: {", ".join(missing_columns)}'}, status=400)

            # Remove empty rows (where all columns are blank)
            df.dropna(how='all', inplace=True)

            # Clean up whitespace from all fields and convert empty strings to None
            # DataFrame.applymap was removed in pandas 3; .map is the same element-wise call
            _clean = lambda x: x.strip() if isinstance(x, str) and x.strip() else None
            df = df.map(_clean) if hasattr(df, 'map') else df.applymap(_clean)

            # Get unique branch codes from the file
            branch_codes_from_file = df['branch_code'].dropna().unique().tolist()

            # Fetch existing branch codes from the database
            with connection.cursor() as cursor:
                cursor.execute("SELECT branchcode FROM branchdetails")
                existing_branch_codes = {row[0] for row in cursor.fetchall()}  # Set for faster lookup

            # Check if any branch_code does not exist in branchdetails
            invalid_branch_codes = [bc for bc in branch_codes_from_file if bc not in existing_branch_codes]
            if invalid_branch_codes:
                return JsonResponse({'error': f'Invalid branch codes: {", ".join(invalid_branch_codes)}. These do not exist in the branchdetails table.'}, status=400)

            # Preprocessing and validation
            valid_products = {'IBFT', 'COC', 'CHEQUE OUTSOURCING', 'BCHQ'}
            for index, row in df.iterrows():
                # Product check
                products = row['products'].split(',') if row['products'] else []
                for product in products:
                    if product not in valid_products:
                        return JsonResponse({'error': f"Invalid product '{product}' in row {index + 1}. Allowed products are IBFT, COC, CHEQUE OUTSOURCING, BCHQ."}, status=400)

                # Rate type and column validation
                fixed_or_not_fixed = row['fixed_or_not_fixed']
                rate_type = row['rate_type']

                if fixed_or_not_fixed == 'not_fixed':
                    if rate_type != 'dynamic' or not row['charges_per_transaction']:
                        return JsonResponse({'error': f"Row {index + 1}: For 'not_fixed', rate_type must be 'dynamic' and value should be in 'charges_per_transaction'."}, status=400)

                elif fixed_or_not_fixed == 'fixed':
                    if rate_type not in ['per_transaction_or_percentage', 'throughput_conditions']:
                        return JsonResponse({'error': f"Row {index + 1}: Invalid rate_type '{rate_type}' for 'fixed'."}, status=400)

            # Prepare data for insertion
            records = []
            for _, row in df.iterrows():
                products = row['products'].split(',') if row['products'] else []
                for product in products:
                    record = tuple(row[col] if pd.notnull(row[col]) else None for col in required_columns)
                    records.append(record)

            if not records:
                return JsonResponse({'error': 'The file is empty or only contains blank rows.'}, status=400)

            # Validate and Insert into database
            with connection.cursor() as cursor:
                for record in records:
                    co_code, company_name, address_line_1, address_line_2, branch_code, debit_ac_no, credit_ac_no, pkr_ac_no, products, fixed_or_not_fixed, rate_type, charges_per_transaction, charges_percentage, condition_1_operator, condition_1_amount, condition_1_charge, condition_2_operator, condition_2_amount, condition_2_charge = record

                    # Fetch existing company details for validation
                    cursor.execute("SELECT co_code, branch_code, debit_ac_no, products FROM paymentcompanydetails WHERE co_code = %s", [co_code])
                    existing_companies = cursor.fetchall()

                    existing_products = set()
                    for company in existing_companies:
                        existing_products.update(company[3].split(','))

                    # Validation checks
                    if any(product in existing_products for product in products.split(',')):
                        return JsonResponse({"error": f"Product '{products}' already exists for company '{co_code}'."}, status=400)

                    for company in existing_companies:
                        if company[1] != branch_code:
                            return JsonResponse({"error": "A different branch code is already assigned to this company."}, status=400)
                        if company[2] != debit_ac_no:
                            return JsonResponse({"error": "A different debit account number is already assigned to this company."}, status=400)

                    # Insert new record
                    insert_query = f'''
                    INSERT INTO paymentcompanydetails (
                        {', '.join(required_columns)}
                    ) VALUES ({', '.join(['%s' for _ in required_columns])})
                    '''

                    cursor.execute(insert_query, record)
                connection.commit()

            # Clean up temporary file
            default_storage.delete(temp_file_path)

            return JsonResponse({'message': 'Bulk import successful!'}, status=200)

        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)

    return JsonResponse({'error': 'Invalid request. Please upload a file.'}, status=400)

def format_rate(
    fixed_or_not_fixed, rate_type,
    charges_per_transaction, charges_percentage,
    condition_1_operator, condition_1_amount, condition_1_charge,
    condition_2_operator, condition_2_amount, condition_2_charge
):
    """
    Generate a human-readable description of the rate structure
    for display in the 'settings.html' table.
    """
    if fixed_or_not_fixed == 'not_fixed':
        # If there's a numeric value, display it; else "N/A".
        display_rate = charges_per_transaction if charges_per_transaction else 'N/A'
        return f"Dynamic Rate: {display_rate} PKR/txn"

    elif fixed_or_not_fixed == 'fixed':
        if rate_type == 'per_transaction_or_percentage':
            display_charge_txn = charges_per_transaction if charges_per_transaction else '0.00'
            display_charge_pct = charges_percentage if charges_percentage else '0.00'
            return f"Fixed: {display_charge_txn} PKR/txn OR {display_charge_pct}%"
        elif rate_type == 'throughput_conditions':
            c1_op = condition_1_operator or '?'
            c1_amt = condition_1_amount if condition_1_amount else 'N/A'
            c1_charge = condition_1_charge if condition_1_charge else 'N/A'

            c2_op = condition_2_operator or '?'
            c2_amt = condition_2_amount if condition_2_amount else 'N/A'
            c2_charge = condition_2_charge if condition_2_charge else 'N/A'

            return (
                f"Throughput: If total {c1_op} {c1_amt}, charge {c1_charge} PKR; "
                f"Else if total {c2_op} {c2_amt}, charge {c2_charge} PKR"
            )

    return "Unknown Rate Structure"

def format_rate(fixed_or_not_fixed, rate_type, charges_per_transaction, charges_percentage,
                condition_1_operator, condition_1_amount, condition_1_charge,
                condition_2_operator, condition_2_amount, condition_2_charge):
    """
    Formats the rate information for display in the table.
    """
    if fixed_or_not_fixed == 'not_fixed':
        # Return dynamic rate (use charges_per_transaction for not_fixed)
        return f"Dynamic Rate: {charges_per_transaction or '0.00'} PKR/txn"
    elif fixed_or_not_fixed == 'fixed':
        if rate_type == 'per_transaction_or_percentage':
            return f"Fixed: {charges_per_transaction or '0.00'} PKR/txn OR {charges_percentage or '0.00'}%"
        elif rate_type == 'throughput_conditions':
            return (
                f"Throughput: If txn {condition_1_operator} {condition_1_amount or 'N/A'}, "
                f"charge {condition_1_charge or 'N/A'} PKR; "
                f"Else if txn {condition_2_operator} {condition_2_amount or 'N/A'}, "
                f"charge {condition_2_charge or 'N/A'} PKR"
            )
    return "Unknown Rate Structure"

#------------------------------------------- Email Invoices ------------------------------------------------------------------
def invoice_index_view(request):
    # Get query parameters
    status = request.GET.get('status', 'all')
    search_query = request.GET.get('search', '').strip()
    page_number = int(request.GET.get('page', 1))
    page_size = int(request.GET.get('page_size', 15))
    sort_field = request.GET.get('sort', 'company_code')  # Default sort field
    sort_order = request.GET.get('order', 'asc').lower()  # Default sort order

    # Validate sort_field and sort_order
    valid_sort_fields = [
        "company_code"
    ]
    sort_field = sort_field if sort_field in valid_sort_fields else "company_code"
    sort_order = "ASC" if sort_order == "asc" else "DESC"

    # Base SQL query for aggregated data
    query = f"""
            SELECT Distinct(company_code)
            FROM public.paymentTransactions
    """

    # Filter by status
    if status == "all":
        pass  # No filter for "all"
    elif status == "Published by Customer":
        query += " WHERE a.status = 'Published by Customer'"
    elif status == "Reject By Publisher":
        query += " WHERE a.status = 'Reject By Publisher'"

    # Filter by search query
    if search_query:
        if "WHERE" not in query:
            query += " WHERE "
        else:
            query += " AND "
        query += "(a.company_code ILIKE %s)"

    # Group by and order by
    query += f"""
            GROUP BY
            company_code
    ORDER BY {sort_field} {sort_order}
    """

    # Pagination
    offset = (page_number - 1) * page_size
    limit_query = query + " LIMIT %s OFFSET %s"

    # Count query
    count_query = f"""
    SELECT COUNT(DISTINCT company_code) FROM (
    {query}
    ) AS subquery
    """

    # Execute queries
    with connection.cursor() as cursor:
        # Total count
        if search_query:
            search_param = f"%{search_query}%"
            cursor.execute(count_query, [search_param])
        else:
            cursor.execute(count_query)

        result = cursor.fetchone()
        total_items = result[0] if result else 0  # Safely handle no rows returned

        # Paginated results
        if total_items > 0:
            if search_query:
                cursor.execute(limit_query, [search_param, page_size, offset])
            else:
                cursor.execute(limit_query, [page_size, offset])
            rows = cursor.fetchall()
        else:
            rows = []

    # Columns for transactions
    columns = [
        "company_code"
    ]

    # Map rows to dictionaries
    transactions = [dict(zip(columns, row)) for row in rows]

    # Pagination metadata
    total_pages = ceil(total_items / page_size)
    start_index = offset + 1
    end_index = min(offset + page_size, total_items)

    # Render the template with context
    return render(request, 'invoice-index.html', {
        'transactions': transactions,
        'total_items': total_items,
        'page_number': page_number,
        'page_size': page_size,
        'total_pages': total_pages,
        'start_index': start_index,
        'end_index': end_index,
        'search_query': search_query,
        'selected_status': status,
        'sort_field': sort_field,
        'sort_order': sort_order.lower(),
    })

#------------------------------------------- Email ---------------------------------------------------------------------------
@custom_login_required
def Email_view(request):
    company_code = request.GET.get('company_code')

    if not company_code:
        return render(request, 'email.html', {'error': 'No company code provided'})

    try:
        # Fetch data from the database using the new query
        with connection.cursor() as cursor:
            cursor.execute("""
            SELECT
    a.payment_mode AS transaction_type,
    COUNT(a.referemce_number) AS total_transactions,
    SUM(CAST(a.amount AS numeric)) AS total_amount,
    b.fixed_or_not_fixed,
    b.rate_type,

    /* ---------------------- Commission Calculation ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            )

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric)
                    ELSE 0
                END
        END
    ) AS AT_commission_charged,

    /* ------------------------- FED Calculation ------------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    ELSE 0
                END
        END
    ) AS fed_charged,

    c.fed_rates,

    /* ---------------------- Total = Commission + FED Amount ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN
                CAST(b.charges_per_transaction AS numeric)
                + (CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric))

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN
                LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                )
                + LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_1_charge AS numeric)
                        + (CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_2_charge AS numeric)
                        + (CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    ELSE 0
                END
        END
    ) AS total_charged,
    TO_CHAR(MAX(a.publish_date::date), 'Month') AS publish_month,
    TO_CHAR(MAX(a.publish_date::date), 'YYYY') AS publish_year
FROM public.paymentTransactions a
LEFT JOIN paymentcompanydetails b ON a.company_code = b.co_code
    AND a.payment_mode = b.products
LEFT JOIN public.branchdetails c ON b.branch_code = c.branchcode
WHERE a.company_code = %s
GROUP BY a.payment_mode, c.fed_rates, b.fixed_or_not_fixed, b.rate_type, b.charges_per_transaction, b.charges_percentage, b.condition_1_amount, b.condition_1_charge, b.condition_2_charge
""", [company_code])

            rows = cursor.fetchall()

        # Convert fetched data to a DataFrame
        df = pd.DataFrame(rows, columns=[
            "payment_mode", "total_transactions", "total_amount",
            "fixed_or_not_fixed", "rate_type", "commission_charged", "fed_charged",
            "fed_rates", "total_charged", "publish_month", "publish_year"
        ])

        publish_month = df['publish_month'].iloc[0].strip()  # Strip removes any extra spaces
        publish_year = df['publish_year'].iloc[0]

        # Calculate total_charged
        total_charged = df['total_charged'].sum()

        # Fetch company details
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT company_name, address_line_1, address_line_2
                FROM paymentcompanydetails
                WHERE co_code = %s
            """, [company_code])
            company_details = cursor.fetchone()

        if not company_details:
            return render(request, 'email.html', {'error': 'Company not found'})

        company_name, address_line_1, address_line_2 = company_details

        # Format numbers in transaction_data
        transaction_data = df.round(2).to_dict(orient="records")

        # Get current date information
        current_date = datetime.now()

        context = {
            "company_name": company_name,
            "address_line_1": address_line_1,
            "address_line_2": address_line_2,
            "transactions": transaction_data,
            "total_charged": total_charged,
            "current_date": current_date.strftime("%B %d, %Y"),
            "publish_month": publish_month,
            "publish_year": publish_year,
            "co_code": company_code,
        }

        return render(request, 'email.html', context)

    except Exception as e:
        return render(request, 'email.html', {'error': f'An error occurred: {str(e)}'})

#------------------------------------------- Individual Email PDF ------------------------------------------------------------
def download_pdf(request):
    company_code = request.GET.get('company_code')
    if not company_code:
        return HttpResponse("No company code provided", status=400)

    try:
        # Fetch transaction data
        with connection.cursor() as cursor:
            cursor.execute("""
                   SELECT
    a.payment_mode AS transaction_type,
    COUNT(a.referemce_number) AS total_transactions,
    SUM(CAST(a.amount AS numeric)) AS total_amount,
    b.fixed_or_not_fixed,
    b.rate_type,

    /* ---------------------- Commission Calculation ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            )

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric)
                    ELSE 0
                END
        END
    ) AS AT_commission_charged,

    /* ------------------------- FED Calculation ------------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    ELSE 0
                END
        END
    ) AS fed_charged,

    c.fed_rates,

    /* ---------------------- Total = Commission + FED Amount ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN
                CAST(b.charges_per_transaction AS numeric)
                + (CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric))

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN
                LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                )
                + LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_1_charge AS numeric)
                        + (CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_2_charge AS numeric)
                        + (CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    ELSE 0
                END
        END
    ) AS total_charged,
    TO_CHAR(MAX(a.publish_date::date), 'Month') AS publish_month,
    TO_CHAR(MAX(a.publish_date::date), 'YYYY') AS publish_year
FROM public.paymentTransactions a
LEFT JOIN paymentcompanydetails b ON a.company_code = b.co_code
    AND a.payment_mode = b.products
LEFT JOIN public.branchdetails c ON b.branch_code = c.branchcode
WHERE a.company_code = %s
GROUP BY a.payment_mode, c.fed_rates, b.fixed_or_not_fixed, b.rate_type, b.charges_per_transaction, b.charges_percentage, b.condition_1_amount, b.condition_1_charge, b.condition_2_charge
""", [company_code])
            rows = cursor.fetchall()

        # Fetch company details
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT company_name, address_line_1, address_line_2
                FROM paymentcompanydetails
                WHERE co_code = %s
            """, [company_code])
            company_details = cursor.fetchone()

        if not company_details:
            return HttpResponse("Company not found", status=404)

        # Extract company details
        company_name, address_line_1, address_line_2 = company_details

        transactions = []
        for row in rows:
            try:
                transactions.append({
                    "payment_mode": row[0],
                    "total_transactions": int(row[1]),
                    "total_amount": float(row[2]),
                    "fixed_or_not_fixed": row[3],
                    "rate_type": row[4],
                    "commission_charged": float(row[5]) if row[5] is not None else 0,  # AT_commission_charged
                    "fed_charged": float(row[6]) if row[6] is not None else 0,        # fed_charged
                    "fed_rates": float(row[7]) if row[7] is not None else 0,          # fed_rates
                    "total_charged": float(row[8]) if row[8] is not None else 0,      # total_charged
                    "publish_month": row[9].strip(),                                  # publish_month
                    "publish_year": row[10]                                           # publish_year
                })
            except (ValueError, TypeError) as e:
                print(f"Error processing row: {row}, Error: {str(e)}")
                continue

        if transactions:
            publish_month = transactions[0]['publish_month']
            publish_year = transactions[0]['publish_year']
        else:
            publish_month = "Unknown"
            publish_year = "Unknown"


        # Calculate overall total_charged
        total_charged = sum(trans["total_charged"] for trans in transactions)

        # Get current date information
        current_date = datetime.now()

        pdf = generate_pdf(
            company_name=company_name,
            current_date=current_date.strftime("%B %d, %Y"),
            co_code=company_code,
            publish_month=publish_month,
            publish_year=publish_year,
            address_line_1=address_line_1,
            address_line_2=address_line_2,
            transactions=transactions,
            total_charged=total_charged,
            logo_path="smartbillapp/static/Images/Logo.png"
        )

        response = HttpResponse(pdf, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="Invoice_{company_code}.pdf"'
        return response

    except Exception as e:
        return HttpResponse(f"An error occurred: {str(e)}", status=500)

#------------------------------------------- Bulk Email PDF ------------------------------------------------------------------
def download_bulk_emails(request):
    try:
        # Step 1: Fetch all unique company codes
        with connection.cursor() as cursor:
            cursor.execute("SELECT DISTINCT company_code FROM paymentTransactions")
            company_codes = [row[0] for row in cursor.fetchall()]

        if not company_codes:
            return HttpResponse("No companies found", status=404)

        # Step 2: Create an in-memory ZIP file
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for company_code in company_codes:
                try:
                    # Fetch company details
                    with connection.cursor() as cursor:
                        cursor.execute("""
                            SELECT company_name, address_line_1, address_line_2
                            FROM paymentcompanydetails
                            WHERE co_code = %s
                        """, [company_code])
                        company_details = cursor.fetchone()

                    if not company_details:
                        continue  # Skip if company details not found

                    company_name, address_line_1, address_line_2 = company_details

                    # Fetch transaction data
                    with connection.cursor() as cursor:
                        cursor.execute("""
                   SELECT
    a.payment_mode AS transaction_type,
    COUNT(a.referemce_number) AS total_transactions,
    SUM(CAST(a.amount AS numeric)) AS total_amount,
    b.fixed_or_not_fixed,
    b.rate_type,

    /* ---------------------- Commission Calculation ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            )

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric)
                    ELSE 0
                END
        END
    ) AS AT_commission_charged,

    /* ------------------------- FED Calculation ------------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN LEAST(
                CAST(b.charges_per_transaction AS numeric),
                CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
            ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric)
                    ELSE 0
                END
        END
    ) AS fed_charged,

    c.fed_rates,

    /* ---------------------- Total = Commission + FED Amount ---------------------- */
    SUM(
        CASE
            WHEN b.fixed_or_not_fixed = 'not_fixed' AND b.rate_type = 'dynamic'
            THEN
                CAST(b.charges_per_transaction AS numeric)
                + (CAST(b.charges_per_transaction AS numeric) * CAST(c.fed_rates AS numeric))

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'per_transaction_or_percentage'
            THEN
                LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                )
                + LEAST(
                    CAST(b.charges_per_transaction AS numeric),
                    CAST(a.amount AS numeric) * CAST(b.charges_percentage AS numeric) / 100
                ) * CAST(c.fed_rates AS numeric)

            WHEN b.fixed_or_not_fixed = 'fixed' AND b.rate_type = 'throughput_conditions'
            THEN
                CASE
                    WHEN CAST(a.amount AS numeric) <= CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_1_charge AS numeric)
                        + (CAST(b.condition_1_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    WHEN CAST(a.amount AS numeric) > CAST(b.condition_1_amount AS numeric)
                    THEN
                        CAST(b.condition_2_charge AS numeric)
                        + (CAST(b.condition_2_charge AS numeric) * CAST(c.fed_rates AS numeric))

                    ELSE 0
                END
        END
    ) AS total_charged,
    TO_CHAR(MAX(a.publish_date::date), 'Month') AS publish_month,
    TO_CHAR(MAX(a.publish_date::date), 'YYYY') AS publish_year
FROM public.paymentTransactions a
LEFT JOIN paymentcompanydetails b ON a.company_code = b.co_code
    AND a.payment_mode = b.products
LEFT JOIN public.branchdetails c ON b.branch_code = c.branchcode
WHERE a.company_code = %s
GROUP BY a.payment_mode, c.fed_rates, b.fixed_or_not_fixed, b.rate_type, b.charges_per_transaction, b.charges_percentage, b.condition_1_amount, b.condition_1_charge, b.condition_2_charge
 """, [company_code])
                        rows = cursor.fetchall()

                    transactions = []
                    for row in rows:
                        try:
                            transactions.append({
                                "payment_mode": row[0],
                                "total_transactions": int(row[1]),
                                "total_amount": float(row[2]),
                                "fixed_or_not_fixed": row[3],
                                "rate_type": row[4],
                                "commission_charged": float(row[5]) if row[5] is not None else 0,  # AT_commission_charged
                                "fed_charged": float(row[6]) if row[6] is not None else 0,        # fed_charged
                                "fed_rates": float(row[7]) if row[7] is not None else 0,          # fed_rates
                                "total_charged": float(row[8]) if row[8] is not None else 0,      # total_charged
                                "publish_month": row[9].strip(),                                  # publish_month
                                "publish_year": row[10]                                           # publish_year
                            })
                        except (ValueError, TypeError) as e:
                            print(f"Error processing row for {company_code}: {str(e)}")
                            continue

                    # Extract the publish month and year from the first transaction (assuming uniformity)
                    if transactions:
                        publish_month = transactions[0]['publish_month']
                        publish_year = transactions[0]['publish_year']
                    else:
                        publish_month = "Unknown"
                        publish_year = "Unknown"

                    # Calculate overall total_charged
                    total_charged = sum(trans["total_charged"] for trans in transactions)

                    # Get current date information
                    current_date = datetime.now()

                    # Generate PDF in memory
                    pdf_buffer = generate_pdf(
                        company_name=company_name,
                        current_date=current_date.strftime("%B %d, %Y"),
                        co_code=company_code,
                        publish_month=publish_month,
                        publish_year=publish_year,
                        address_line_1=address_line_1,
                        address_line_2=address_line_2,
                        transactions=transactions,
                        total_charged=total_charged,
                        logo_path="payapp/static/Images/Alfa Logo.png"
                    )

                    # Add the generated PDF to the ZIP file
                    zip_file.writestr(f"Invoice_{company_code}.pdf", pdf_buffer)

                except Exception as e:
                    print(f"Error generating PDF for {company_code}: {str(e)}")
                    continue

        # Step 3: Return the ZIP file for download
        zip_buffer.seek(0)
        response = HttpResponse(zip_buffer, content_type="application/zip")
        response["Content-Disposition"] = 'attachment; filename="Bulk_Invoices.zip"'
        return response

    except Exception as e:
        return HttpResponse(f"An error occurred: {str(e)}", status=500)

#------------------------------------------- Diagnostic View for Database Testing ----------------------------------------
@custom_login_required
def diagnostic_view(request):
    """Diagnostic view to test database connectivity and query results"""
    diagnostic_info = []
    
    try:
        with connection.cursor() as cursor:
            # Test 1: Check if table exists
            cursor.execute("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_name = 'paymentcompanydetails'
                )
            """)
            table_exists = cursor.fetchone()[0]
            diagnostic_info.append(f"Table 'paymentcompanydetails' exists: {table_exists}")
            
            if table_exists:
                # Test 2: Count total records
                cursor.execute("SELECT COUNT(*) FROM paymentcompanydetails")
                total_count = cursor.fetchone()[0]
                diagnostic_info.append(f"Total records in table: {total_count}")
                
                # Test 3: Get first 5 records
                cursor.execute("SELECT co_code, company_name FROM paymentcompanydetails LIMIT 5")
                sample_records = cursor.fetchall()
                diagnostic_info.append(f"Sample records (first 5):")
                for i, record in enumerate(sample_records, 1):
                    diagnostic_info.append(f"  {i}. Code: {record[0]}, Name: {record[1]}")
                
                # Test 4: Test the exact query from settings_view
                search_pattern = "%%"
                cursor.execute("""
                    SELECT COUNT(*)
                    FROM paymentcompanydetails
                    WHERE
                        CAST(COALESCE(company_name, '') AS TEXT) ILIKE %s OR
                        CAST(COALESCE(co_code, '') AS TEXT) ILIKE %s OR
                        CAST(COALESCE(branch_code, '') AS TEXT) ILIKE %s OR
                        CAST(COALESCE(debit_ac_no, '') AS TEXT) ILIKE %s OR
                        CAST(COALESCE(products, '') AS TEXT) ILIKE %s OR
                        CAST(COALESCE(fixed_or_not_fixed, '') AS TEXT) ILIKE %s
                """, [search_pattern]*6)
                filtered_count = cursor.fetchone()[0]
                diagnostic_info.append(f"Records matching settings query filter: {filtered_count}")
                
    except Exception as e:
        diagnostic_info.append(f"Database Error: {str(e)}")
    
    # Return as plain text response for easy reading
    response_text = "\n".join(diagnostic_info)
    return HttpResponse(f"<pre>{response_text}</pre>", content_type="text/html")

#------------------------------------------- Voucher -------------------------------------------------------------------------
@custom_login_required
def voucher_view(request):
    current_month = datetime.now().strftime('%m')
    current_year = datetime.now().strftime('%Y')

    query = '''
             WITH calculated_commissions AS (
    SELECT t.company_code, t.company_name, c.fixed_or_not_fixed, c.rate_type, b.fed_rates,
        c.debit_ac_no, c.credit_ac_no, c.pkr_ac_no,

        /* ---------------------- Commission Calculation ---------------------- */
        SUM(
            CASE
                WHEN c.fixed_or_not_fixed = 'not_fixed' AND c.rate_type = 'dynamic'
                THEN CAST(c.charges_per_transaction AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'per_transaction_or_percentage'
                THEN LEAST(
                    CAST(c.charges_per_transaction AS numeric),
                    CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                )

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'throughput_conditions'
                THEN
                    CASE
                        WHEN CAST(t.amount AS numeric) <= CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_1_charge AS numeric)
                        WHEN CAST(t.amount AS numeric) > CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_2_charge AS numeric)
                        ELSE 0
                    END
            END
        ) AS commission,

        /* ------------------------- FED Calculation ------------------------- */
        SUM(
            CASE
                WHEN c.fixed_or_not_fixed = 'not_fixed' AND c.rate_type = 'dynamic'
                THEN CAST(c.charges_per_transaction AS numeric) * CAST(b.fed_rates AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'per_transaction_or_percentage'
                THEN LEAST(
                    CAST(c.charges_per_transaction AS numeric),
                    CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                ) * CAST(b.fed_rates AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'throughput_conditions'
                THEN
                    CASE
                        WHEN CAST(t.amount AS numeric) <= CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_1_charge AS numeric) * CAST(b.fed_rates AS numeric)
                        WHEN CAST(t.amount AS numeric) > CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_2_charge AS numeric) * CAST(b.fed_rates AS numeric)
                        ELSE 0
                    END
            END
        ) AS fed_amount,

        /* ---------------------- Total = Commission + FED Amount ---------------------- */
        SUM(
            CASE
                WHEN c.fixed_or_not_fixed = 'not_fixed' AND c.rate_type = 'dynamic'
                THEN
                    CAST(c.charges_per_transaction AS numeric)
                    + (CAST(c.charges_per_transaction AS numeric) * CAST(b.fed_rates AS numeric))

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'per_transaction_or_percentage'
                THEN
                    LEAST(
                        CAST(c.charges_per_transaction AS numeric),
                        CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                    )
                    + LEAST(
                        CAST(c.charges_per_transaction AS numeric),
                        CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                    ) * CAST(b.fed_rates AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'throughput_conditions'
                THEN
                    CASE
                        WHEN CAST(t.amount AS numeric) <= CAST(c.condition_1_amount AS numeric)
                        THEN
                            CAST(c.condition_1_charge AS numeric)
                            + (CAST(c.condition_1_charge AS numeric) * CAST(b.fed_rates AS numeric))

                        WHEN CAST(t.amount AS numeric) > CAST(c.condition_1_amount AS numeric)
                        THEN
                            CAST(c.condition_2_charge AS numeric)
                            + (CAST(c.condition_2_charge AS numeric) * CAST(b.fed_rates AS numeric))

                        ELSE 0
                    END
            END
        ) AS total_amount,

        b.fed_rates,
        t.publish_date

    FROM public.paymentTransactions t
        LEFT JOIN public.paymentcompanydetails c
            ON t.company_code = c.co_code
            AND t.payment_mode = c.products
        LEFT JOIN public.branchdetails b
            ON c.branch_code = b.branchcode
    WHERE t.payment_mode IN ('COC', 'BCHQ', 'CHEQUE OUTSOURCING', 'IBFT')
    GROUP BY
        c.condition_1_charge, c.condition_2_charge,
        t.company_code, t.company_name,
        c.debit_ac_no, c.credit_ac_no, c.pkr_ac_no,
        b.fed_rates, c.rate_type, c.fixed_or_not_fixed,
        c.charges_per_transaction, c.charges_percentage,
        c.condition_1_amount, c.condition_2_amount,
        t.publish_date
)
SELECT
    company_code,
    company_name,
    debit_ac_no,
    credit_ac_no,
    pkr_ac_no,
    SUM(commission) AS total_alfa_commission,
    SUM(fed_amount) AS total_fed_commission,
    CASE
        WHEN credit_ac_no = 'PL52032' THEN 'ATPAY' || TO_CHAR(MAX(publish_date::date), 'MMYY') || company_code
        WHEN credit_ac_no = 'PL55597' THEN 'ATPAY' || TO_CHAR(MAX(publish_date::date), 'MMYY') || company_code
        ELSE NULL
    END AS alfa_narration,

    'ATFED' || TO_CHAR(MAX(publish_date::date), 'MMYY') || company_code AS fed_narration
FROM calculated_commissions
GROUP BY
    company_code,
    company_name,
    debit_ac_no,
    credit_ac_no,
    pkr_ac_no
ORDER BY company_code;
    '''

    with connection.cursor() as cursor:
        cursor.execute(query)
        rows = cursor.fetchall()

    table_data = []
    for row in rows:
        # Add row for Alfa Commission
        table_data.append({
            "co_code": row[0],
            "company_name": row[1],
            "debit": row[2],
            "credit": row[3],
            "commission": row[5],  # Alfa Commission
            "narration": row[7]   # Alfa Narration
        })
        # Add row for FED Commission
        table_data.append({
            "co_code": row[0],
            "company_name": row[1],
            "debit": row[2],
            "credit": row[4],     # PKR Account Number
            "commission": row[6], # FED Commission
            "narration": row[8]   # FED Narration
        })

    # Pagination setup
    items_per_page = int(request.GET.get('items_per_page', 25))  # Default to 25 items per page
    page = request.GET.get('page', 1)

    paginator = Paginator(table_data, items_per_page)
    try:
        paginated_data = paginator.page(page)
    except PageNotAnInteger:
        paginated_data = paginator.page(1)
    except EmptyPage:
        paginated_data = paginator.page(paginator.num_pages)

    context = {
        'table_data': paginated_data,  # Paginated table data
        'data': paginated_data,       # For pagination links
        'items_per_page': items_per_page,
    }

    return render(request, 'voucher.html', context)

#------------------------------------------- Monthly Voucher Download --------------------------------------------------------
def voucher_bulk_export_view(request):
    current_month = datetime.now().strftime('%m')
    current_year = datetime.now().strftime('%Y')

    # The query remains the same as in `voucher_view`
    query = '''
              WITH calculated_commissions AS (
    SELECT t.company_code, t.company_name, c.fixed_or_not_fixed, c.rate_type, b.fed_rates,
        c.debit_ac_no, c.credit_ac_no, c.pkr_ac_no,

        /* ---------------------- Commission Calculation ---------------------- */
        SUM(
            CASE
                WHEN c.fixed_or_not_fixed = 'not_fixed' AND c.rate_type = 'dynamic'
                THEN CAST(c.charges_per_transaction AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'per_transaction_or_percentage'
                THEN LEAST(
                    CAST(c.charges_per_transaction AS numeric),
                    CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                )

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'throughput_conditions'
                THEN
                    CASE
                        WHEN CAST(t.amount AS numeric) <= CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_1_charge AS numeric)
                        WHEN CAST(t.amount AS numeric) > CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_2_charge AS numeric)
                        ELSE 0
                    END
            END
        ) AS commission,

        /* ------------------------- FED Calculation ------------------------- */
        SUM(
            CASE
                WHEN c.fixed_or_not_fixed = 'not_fixed' AND c.rate_type = 'dynamic'
                THEN CAST(c.charges_per_transaction AS numeric) * CAST(b.fed_rates AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'per_transaction_or_percentage'
                THEN LEAST(
                    CAST(c.charges_per_transaction AS numeric),
                    CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                ) * CAST(b.fed_rates AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'throughput_conditions'
                THEN
                    CASE
                        WHEN CAST(t.amount AS numeric) <= CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_1_charge AS numeric) * CAST(b.fed_rates AS numeric)
                        WHEN CAST(t.amount AS numeric) > CAST(c.condition_1_amount AS numeric)
                        THEN CAST(c.condition_2_charge AS numeric) * CAST(b.fed_rates AS numeric)
                        ELSE 0
                    END
            END
        ) AS fed_amount,

        /* ---------------------- Total = Commission + FED Amount ---------------------- */
        SUM(
            CASE
                WHEN c.fixed_or_not_fixed = 'not_fixed' AND c.rate_type = 'dynamic'
                THEN
                    CAST(c.charges_per_transaction AS numeric)
                    + (CAST(c.charges_per_transaction AS numeric) * CAST(b.fed_rates AS numeric))

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'per_transaction_or_percentage'
                THEN
                    LEAST(
                        CAST(c.charges_per_transaction AS numeric),
                        CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                    )
                    + LEAST(
                        CAST(c.charges_per_transaction AS numeric),
                        CAST(t.amount AS numeric) * CAST(c.charges_percentage AS numeric) / 100
                    ) * CAST(b.fed_rates AS numeric)

                WHEN c.fixed_or_not_fixed = 'fixed' AND c.rate_type = 'throughput_conditions'
                THEN
                    CASE
                        WHEN CAST(t.amount AS numeric) <= CAST(c.condition_1_amount AS numeric)
                        THEN
                            CAST(c.condition_1_charge AS numeric)
                            + (CAST(c.condition_1_charge AS numeric) * CAST(b.fed_rates AS numeric))

                        WHEN CAST(t.amount AS numeric) > CAST(c.condition_1_amount AS numeric)
                        THEN
                            CAST(c.condition_2_charge AS numeric)
                            + (CAST(c.condition_2_charge AS numeric) * CAST(b.fed_rates AS numeric))

                        ELSE 0
                    END
            END
        ) AS total_amount,

        b.fed_rates,
        t.publish_date

    FROM public.paymentTransactions t
        LEFT JOIN public.paymentcompanydetails c
            ON t.company_code = c.co_code
            AND t.payment_mode = c.products
        LEFT JOIN public.branchdetails b
            ON c.branch_code = b.branchcode
    WHERE t.payment_mode IN ('COC', 'BCHQ', 'CHEQUE OUTSOURCING', 'IBFT')
    GROUP BY
        c.condition_1_charge, c.condition_2_charge,
        t.company_code, t.company_name,
        c.debit_ac_no, c.credit_ac_no, c.pkr_ac_no,
        b.fed_rates, c.rate_type, c.fixed_or_not_fixed,
        c.charges_per_transaction, c.charges_percentage,
        c.condition_1_amount, c.condition_2_amount,
        t.publish_date
)
SELECT
    company_code,
    company_name,
    debit_ac_no,
    credit_ac_no,
    pkr_ac_no,
    SUM(commission) AS total_alfa_commission,
    SUM(fed_amount) AS total_fed_commission,
    CASE
        WHEN credit_ac_no = 'PL52032' THEN 'ATPAY' || TO_CHAR(MAX(publish_date::date), 'MMYY') || company_code
        WHEN credit_ac_no = 'PL55597' THEN 'ATPAY' || TO_CHAR(MAX(publish_date::date), 'MMYY') || company_code
        ELSE NULL
    END AS alfa_narration,

    'ATFED' || TO_CHAR(MAX(publish_date::date), 'MMYY') || company_code AS fed_narration
FROM calculated_commissions
GROUP BY
    company_code,
    company_name,
    debit_ac_no,
    credit_ac_no,
    pkr_ac_no
ORDER BY company_code;
    '''

    with connection.cursor() as cursor:
        cursor.execute(query)
        rows = cursor.fetchall()

    # Create Excel workbook and sheet
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Voucher Report"

    # Add headers
    headers = [
        "Company Code", "Company Name", "Debit", "Credit", "Commission", "Narration"
    ]
    sheet.append(headers)

    # Add data rows
    for row in rows:
        # Alfa Commission row
        sheet.append([
            row[0],  # company_code
            row[1],  # company_name
            row[2],  # debit_ac_no
            row[3],  # credit_ac_no (PL52032 or PL55597)
            row[5],  # total_alfa_commission
            row[7],  # alfa_narration
        ])
        # FED Commission row
        sheet.append([
            row[0],  # company_code
            row[1],  # company_name
            row[2],  # debit_ac_no
            row[4],  # pkr_ac_no
            row[6],  # total_fed_commission
            row[8],  # fed_narration
        ])

    # Set column widths for better readability
    for col in sheet.columns:
        max_length = max(len(str(cell.value)) if cell.value else 0 for cell in col)
        col_letter = col[0].column_letter
        sheet.column_dimensions[col_letter].width = max_length + 2

    # Prepare HTTP response
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = 'attachment; filename="Voucher_Report.xlsx"'

    # Save workbook to response
    workbook.save(response)
    return response

@custom_login_required
def insights(request):
    chart_json = generate_interactive_pie_chart()

    # Ensure chart_json is never None
    if not chart_json:
        chart_json = json.dumps({})  # Set to empty JSON if no data

    ibft_data = ibft_card()
    coc_data = coc_card()
    bchq_data = bchq_card()
    chq_outsource_data = chq_outsource_card()
    leaderboard = fetch_leaderboard()
    daily_trend = fetch_daily_trend()

    return render(request, 'insights.html', {
        'daily_trend': daily_trend,
        'chart_json': chart_json,  # JSON-encoded data
        'ibft_card': ibft_data,
        'coc_card': coc_data,
        'bchq_card': bchq_data,
        'chq_outsource_card': chq_outsource_data,
        'leaderboard': leaderboard
    })

#------------------------------------------- Login ------------------------------------------------------------------
# Secure session token generation
# --- Generate secure session token ---
def generate_session_token(username):
    secret_key = settings.SECRET_KEY
    salt = uuid.uuid4().hex
    timestamp = str(int(time.time()))
    raw_token = f"{username}{secret_key}{salt}{timestamp}"
    return hashlib.sha256(raw_token.encode()).hexdigest()

# --- Rate limit tracking ---
LOGIN_ATTEMPTS = {}

def login_view(request):
    request.session.flush()  # Prevent session fixation

    if request.method == "POST":
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        current_time = datetime.now()

        # Rate limiting logic
        if username in LOGIN_ATTEMPTS:
            last_attempt, attempt_count = LOGIN_ATTEMPTS[username]
            if attempt_count >= 5 and (current_time - last_attempt).seconds < 300:
                messages.error(request, 'Too many failed attempts. Try again later.')
                return render(request, 'login.html')

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT username FROM users WHERE username = %s AND password = %s",
                    [username, password]
                )
                user = cursor.fetchone()

            if not user:
                messages.error(request, 'Invalid credentials.')
                LOGIN_ATTEMPTS[username] = (current_time, LOGIN_ATTEMPTS.get(username, (current_time, 0))[1] + 1)
                return render(request, 'login.html')

            # ✅ Masked name logic
            formatted_name = ' '.join(part.capitalize() for part in username.split('.'))
            masked_name = ' '.join(part[0] + "*" * (len(part) - 1) for part in formatted_name.split())

            # ✅ Save session data
            request.session['authenticated_user'] = masked_name
            request.session['session_token'] = generate_session_token(username)
            request.session['is_authenticated'] = True
            request.session.set_expiry(1800)  # 30 min

            if username in LOGIN_ATTEMPTS:
                del LOGIN_ATTEMPTS[username]

            return redirect('home')

        except Exception as e:
            messages.error(request, 'An error occurred. Please try again later.')
            return render(request, 'login.html')

    return render(request, 'login.html')

#------------------------------------------- Logout -----------------------------------------------------------------
def logout_view(request):
    logout(request)  # Logs out the user
    messages.success(request, 'You have been logged out successfully.')
    return redirect('login_view')  # Redirect to 'login_view', not 'login'