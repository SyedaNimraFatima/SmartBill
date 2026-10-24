from django.urls import path, include
from . import views
from . import ml_views
from . import invoice_email
from . import ai_email

urlpatterns = [

    #Insights Page
    path('', views.login_view, name='login_view'),

    # Home Page
    path('main.html', views.home_view, name='home'),
    path('bulk-export/', views.bulk_export_view, name='bulk_export'),

    #Insights Page
    path('insights/', views.insights, name='insights'),

    # Predictive Analytics (ML layer)
    path('predictive/', ml_views.predictive_analytics, name='predictive_analytics'),
    path('predictive/anomalies.csv', ml_views.anomalies_csv, name='anomalies_csv'),

    # Voucher Page
    path('voucher/', views.voucher_view, name='voucher'),
    path('voucher-bulk-export/', views.voucher_bulk_export_view, name='voucher_bulk_export'),
    path('download-bulk-email/', views.download_bulk_emails, name='download_bulk_emails'),

    # Settings Page
    path('settings/', views.settings_view, name='settings'),
    path('bulk-import-companies/', views.bulk_import_companies, name='bulk_import_companies'),
    path('add-branch/', views.add_branch_view, name='add-branch'),
    path('get-branches/', views.get_branches, name='get-branches'),
    path('get-branch/<str:branchcode>/', views.get_branch, name='get-branch'),
    path('update-branch/<str:branchcode>/', views.update_branch, name='update-branch'),
    path('delete-branch/<str:branchcode>/', views.delete_branch, name='delete-branch'),
    path('view-branches/', views.view_branches, name='view-branches'),
    path('diagnostic/', views.diagnostic_view, name='diagnostic'),

    #Email Page
    path('download_pdf/', views.download_pdf, name='download_pdf'),
    path('email-invoice/', invoice_email.email_invoice, name='email_invoice'),
    path('email-invoice/ai-draft/', ai_email.ai_draft_email, name='ai_draft_email'),

    # Company Management
    path('add-company/', views.add_company_view, name='add_company'),
    path('update-company/', views.update_company_view, name='update_company'),
    path('delete-company/', views.delete_company_view, name='delete_company'),

    # Invoice Management
    path('invoice-index/', views.invoice_index_view, name='invoice_index_view'),
    path('Email/', views.Email_view, name='Email_view'),

    # File Upload
    path('upload/', views.upload_file_view, name='upload_file'),
    path('download-missing-records/', views.download_missing_records, name='download_missing_records'),

    #Logout Page
    path('login/', views.logout_view, name='logout_view'),  # Logout URL
]
