# SmartBill - A Cash Management Payment System

A Django-based web application designed to automate and streamline cash management payment processing for financial institutions. This system transforms manual Excel-based charge calculations into an efficient, automated solution capable of handling 8M+ monthly transaction records with advanced PostgreSQL database operations.

---

## 📚 Table of Contents

- [Project Overview](#project-overview)
- [Features](#features)
- [Technology Stack](#technology-stack)
- [Key Benefits & Business Impact](#key-benefits--business-impact)
- [Dashboard Components](#dashboard-components)
- [Installation](#installation)
- [Usage](#usage)
- [Data Processing](#data-processing)
- [Future Enhancements](#future-enhancements)
- [Contributing](#contributing)
- [License](#license)
- [Support](#support)
- [Repository Information](#repository-information)

---

## 🚀 Project Overview

The SmartBill Cash Management Payment System revolutionizes how financial institutions calculate and manage client charges for transaction processing. Previously, businesses spent approximately 3 weeks manually calculating charges across multiple Excel sheets for 8M+ monthly records. This system reduces that time to just 3–5 minutes through automated file upload and processing.

The application leverages advanced PostgreSQL database operations including Complex Common Table Expressions (CTEs) and sophisticated JOIN operations to efficiently process massive datasets and generate accurate billing calculations.

**The application processes transactions across various banking channels including:**

- Banker Cheque (BCHQ)
- Cash on Counter (COC)
- Inter Bank Fund Transfer (IBFT)
- Cheque Outsourcing
- And other financial products

---

## ⚙️ Features

### Core Functionality

- **Automated Charge Calculation**: Eliminates manual Excel-based calculations  
- **Bulk Data Processing**: Handles 8M+ records monthly with optimized PostgreSQL queries  
- **Advanced Database Operations**: Utilizes Complex CTEs and JOIN operations for efficient data processing  
- **Multi-Channel Support**: Processes various banking products and services  
- **Real-time Analytics**: Interactive dashboards with insights and visualizations  
- **PDF Report Generation**: Automated report creation and export  
- **Excel Integration**: Import/export capabilities with advanced formatting  
- **Optimized Query Performance**: Complex database queries for lightning-fast data retrieval  

### Analytics & Insights

- **Transaction Summary**: Total amount processed by product type  
- **Customer Leaderboard**: Top customers ranked by transaction volume  
- **Product Utilization**: Interactive pie charts showing product usage percentages  
- **Performance Metrics**: Comprehensive transaction analytics  

### 🔒 Enterprise Security

- **Session Management**: Secure session handling with configurable timeouts  
- **CSRF Protection**: Built-in security against cross-site request forgery  
- **Database Security**: PostgreSQL security best practices implementation  
- **Data Integrity**: Transaction-safe operations with proper error handling  

---

## 💼 Key Benefits & Business Impact

| Before                       | After                        |
|-----------------------------|------------------------------|
| 3 weeks manual processing   | 3–5 minutes automated upload |
| Multiple Excel sheets       | Single unified system        |
| Error-prone manual work     | Automated accurate results   |
| Frequent application crashes| Robust handling of large data|
| Scattered data management   | Centralized database system  |

---

## 🧰 Technology Stack

### Backend

- Django – Web framework  
- Python – Core programming language  
- PostgreSQL – Primary database with advanced query optimization  
- Complex SQL Operations – CTEs, JOINs, and advanced query patterns  

### Data Processing & Analytics

- Pandas – Data manipulation and analysis  
- Plotly – Interactive data visualizations  
- Matplotlib – Statistical plotting  
- OpenPyXL – Excel file processing  

### Frontend

- Bootstrap 5.3.3 – Responsive UI framework  
- Font Awesome 6.5.1 – Icon library  
- HTML/CSS/JavaScript – Frontend technologies  

### Reporting & Documentation

- ReportLab – PDF generation  
- SMTP – Email functionality for report distribution  

---

## 💡 Key Features & Technical Highlights

### 🚀 Performance Optimization

- PostgreSQL Powerhouse  
- Complex CTEs  
- Strategic JOINs  
- 8M+ Record Processing

### 💡 Smart Analytics

- Real-time Dashboards  
- Customer Intelligence  
- Product Performance  
- Predictive Metrics

---

## 📊 Dashboard Components

### 1. Transaction Overview

- Total transaction amounts by product  
- Monthly processing volumes  
- Performance metrics and KPIs  

### 2. Customer Analytics

- Customer leaderboard based on transaction volume  
- Customer segmentation and insights  
- Revenue contribution analysis  

### 3. Product Performance

- Product utilization percentages  
- Interactive pie charts for visual analysis  
- Channel-wise transaction distribution  

### 4. Reports & Export

- PDF report generation  
- Excel export functionality  
- Automated billing statements  

---

## 🛠️ Installation

### Prerequisites

- Python 3.8+  
- Django 4.0+  
- PostgreSQL 12+  
- Required Python packages (see `requirements.txt`)  

### Setup Instructions

```bash
# Clone the repository
git clone https://github.com/SyedaNimraFatima/SmartBill.git
cd SmartBill

# Create virtual environment
python -m venv venv
# Activate it:
source venv/bin/activate       # On macOS/Linux
venv\Scripts\activate          # On Windows

# Install dependencies
pip install -r requirements.txt
```

## ⚙️ Configure PostgreSQL Database

Update `settings.py`:

```python
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'smartbill_db',
        'USER': 'your_username',
        'PASSWORD': 'your_password',
        'HOST': 'localhost',
        'PORT': '5432',
    }
}
```

## 🛠️ Run Migrations

```bash
python manage.py makemigrations
python manage.py migrate
```

## 👤 Create Superuser

```bash
python manage.py createsuperuser
```

## ▶️ Run the Application

```bash
python manage.py runserver
```

Access it at: [http://127.0.0.1:8000/](http://127.0.0.1:8000/)

---

## 🧪 Usage

### File Upload Process

- Login with your credentials
- Upload Excel file
- Processing takes ~3–5 minutes
- Reports are generated automatically

### Dashboard Navigation

- View real-time analytics
- Generate and download reports
- Explore customer leaderboard
- Visualize product usage

### Data Export

- PDF billing reports
- Excel exports
- Bulk file handling

---

## 🔄 Data Processing

### Database Architecture

- JOINs for comprehensive analysis
- Indexed tables for high performance
- Optimized SQL queries for real-time responsiveness

### Transaction Types

- IBFT Transactions
- COC Operations
- Banker Cheques
- Outsourced Cheques
- Custom-configurable products

---

## 🔮 Future Enhancements

### Planned Features

- Automated email reports
- Role-based access control
- Predictive analytics
- RESTful APIs
- Native mobile app
- Real-time notifications

### Technical Improvements

- Query caching
- Connection pooling
- Horizontal scaling
- Auto backups
- Query monitoring

---

## 🤝 Contributing

We welcome contributions to improve the Cash Management Payment System!

### How to Contribute

1. Fork the repository
2. Create a feature branch:

```bash
git checkout -b feature/descriptionOfWhatYouAreAdding
```

3. Commit your changes:

```bash
git commit -m "Add descriptionOfWhatYouAreAdding"
```

4. Push to GitHub:

```bash
git push origin feature/descriptionOfWhatYouAreAdding
```

5. Open a Pull Request

### Contribution Guidelines

- Follow PEP 8
- Write efficient PostgreSQL queries
- Add tests for new features
- Update documentation
- Ensure backward compatibility
- Optimize for large datasets

---

## 👩‍💻 My Role

I designed and built SmartBill independently during my role as a Data Scientist,
owning the full project lifecycle:

- **Requirements:** Worked with business stakeholders to understand the manual,
  Excel-based billing process and its pain points (≈3 weeks per monthly cycle,
  frequent crashes on large files).
- **Data analysis:** Mapped the charge rules across banking products (IBFT, COC,
  Banker Cheque, Cheque Outsourcing) and identified data quality issues in source files.
- **Database design:** Designed the PostgreSQL schema and wrote optimised queries
  using CTEs, JOINs and indexing to process 8M+ monthly records.
- **Backend development:** Built the Django application for file upload,
  automated charge calculation and report generation.
- **Analytics & visualisation:** Developed dashboards (Plotly) for transaction
  summaries, customer leaderboards and product utilisation.
- **Reporting:** Automated PDF and Excel billing reports.
- **Deployment & handover:** Tested with real monthly data, deployed for business
  use and supported users after rollout.

**Outcome:** Reduced monthly billing processing time from ~3 weeks to 3–5 minutes.

> Note: This repository is a sanitised version. All client data, institution names
> and proprietary details have been removed; sample data is synthetic.

--- 

## 🆘 Support

- Open an issue on GitHub
- Email: coolgirldatascientist@gmail.com
- Refer to documentation for troubleshooting

---

## 📁 Repository Information

GitHub: [https://github.com/SyedaNimraFatima/SmartBill.git](https://github.com/SyedaNimraFatima/SmartBill.git)

> ⚠️ Note: This system currently operates without role-based access control but includes session timeout functionality for basic security. Future versions will include comprehensive user management and role-based permissions.
