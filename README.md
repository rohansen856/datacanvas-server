# DataCanvas FastAPI Server

A comprehensive web-based data analysis application with **MySQL database integration**. This FastAPI server provides end-to-end data processing, visualization, and governance capabilities through a REST API and modern web interface, supporting both CSV file analysis and persistent MySQL database storage.

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Installation](#installation)
- [Usage](#usage)
- [API Documentation](#api-documentation)
- [Web Interface](#web-interface)
- [Data Processing Features](#data-processing-features)
- [Architecture](#architecture)
- [Testing](#testing)
- [Known Issues](#known-issues)

## Overview

DataCanvas is a comprehensive data analysis platform that allows users to:

- Upload and process CSV files
- **Store datasets persistently in MySQL database**
- **Switch seamlessly between CSV and database modes**
- Apply complex data transformations and filters
- Generate interactive visualizations
- Create governed data views with lineage tracking
- Archive data projects
- Manage data snapshots
- **Maintain data across sessions with MySQL persistence**

The FastAPI server version removes all PySide6 dependencies and provides a pure web-based experience while maintaining full functionality from the original desktop application.

## Features

### Core Data Operations
- ✅ **CSV Upload**: Single file and multi-file folder upload with automatic type inference
- ✅ **MySQL Integration**: Full database persistence with SQLAlchemy ORM
- ✅ **Hybrid Data Sources**: Seamless switching between CSV and database modes
- ✅ **Dataset Management**: Create, read, update, delete datasets in MySQL
- ✅ **Data Filtering**: Column selection and row filtering with advanced expressions
- ✅ **Formula Engine**: Pandas eval() expressions with enhancements
- ✅ **Data Preview**: Display first 1000 rows with responsive table interface
- ✅ **Column Management**: Search, select, and filter columns dynamically

### Visualization
- ✅ **Correlation Heatmap**: Automatic correlation analysis for numeric columns
- ✅ **Scatter Plots**: X/Y scatter plots with customizable axes
- ✅ **Bar Charts**: Top-N bar charts with automatic data selection
- ✅ **Chart Export**: Base64-encoded PNG images for web display

### Data Governance
- ✅ **Governed Views**: Export datasets with mandatory purpose statements (≥10 chars)
- ✅ **Lineage Tracking**: SHA256 hashing and JSON manifest for data integrity
- ✅ **Archival System**: ZIP compression of governed views with timestamps
- ✅ **Snapshot Management**: Create project snapshots with custom labels

### Advanced Features
- ✅ **Formula Processing**: Automatic column quoting, percentage conversion, median injection
- ✅ **Type Inference**: Automatic numeric type detection (>70% threshold)
- ✅ **Multi-file Merge**: Outer join concatenation of multiple CSV files
- ✅ **Command Suggestions**: Autocomplete for column names and functions
- ✅ **Health Monitoring**: Built-in health check endpoint
- ✅ **Data Lineage**: Track transformation history in database
- ✅ **Dynamic Schema**: Automatic table creation for varied CSV structures
- ✅ **Session Persistence**: Data survives server restarts with MySQL

## Installation

### Requirements

```bash
pip install -r requirements.txt
```

Required packages:
- fastapi
- uvicorn[standard]
- pandas
- numpy
- matplotlib
- seaborn
- jinja2
- python-multipart
- **sqlalchemy** (MySQL ORM)
- **pymysql** (MySQL connector)
- **python-dotenv** (Environment configuration)

### Setup

1. Clone or download the project files
2. Install dependencies: `pip install -r requirements.txt`
3. **Configure MySQL Database**:
   ```bash
   # Start MySQL server (ensure it's running)
   sudo systemctl start mysql
   
   # Create database (use your MySQL credentials)
   mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS hmai;"
   ```
4. **Configure Environment** (`.env` file):
   ```env
   MYSQL_HOST=localhost
   MYSQL_USER=root
   MYSQL_PASSWORD=root
   MYSQL_DATABASE=hmai
   MYSQL_PORT=3306
   ```
5. Ensure required directories exist (automatically created on startup):
   - `governed_views/` - Exported datasets with lineage
   - `archives/` - ZIP archives of governed views
   - `projects/` - Snapshot CSV files
   - `uploads/` - Temporary file storage
   - `static/` - Web assets

## Usage

### Starting the Server

```bash
# Basic startup
python main.py

# Custom configuration
python main.py --host 0.0.0.0 --port 8000 --reload

# Command line options
python main.py --help
```

**Server Options:**
- `--host HOST`: Host to bind to (default: 0.0.0.0)
- `--port PORT`: Port number (default: 8000)
- `--reload`: Enable auto-reload for development
- `--log-level LEVEL`: Set logging level (default: info)

### Access Points

- **Web Interface**: http://localhost:8000
- **API Documentation**: http://localhost:8000/docs
- **Health Check**: http://localhost:8000/api/health

## API Documentation

### Dataset Management

#### Upload CSV File
```http
POST /api/dataset/upload
Content-Type: multipart/form-data

file: CSV file
```

#### Upload Multiple CSV Files
```http
POST /api/dataset/upload/folder
Content-Type: multipart/form-data

files: Multiple CSV files
```

#### Get Dataset Information
```http
GET /api/dataset/info
```

Response:
```json
{
  "rows": 1000,
  "columns": 38,
  "numeric_columns": 29,
  "missing_values": 166,
  "dtypes": {"int64": 27, "object": 9, "float64": 2},
  "current_section": "Home",
  "message": "Data loaded successfully"
}
```

#### Get Dataset Preview
```http
GET /api/dataset/data
```

#### Get Column Information
```http
GET /api/dataset/columns
```

#### Filter Columns
```http
POST /api/dataset/filter/columns
Content-Type: application/json

{
  "columns": ["col1", "col2", "col3"],
  "show_only": false
}
```

#### Execute Command/Formula
```http
POST /api/dataset/command
Content-Type: application/json

{
  "command": "new_column = col1 + col2"
}
```

### Data Visualization

#### Generate Correlation Heatmap
```http
GET /api/charts/correlation
```

#### Generate Scatter Plot
```http
GET /api/charts/scatter?x_col=column1&y_col=column2
```

#### Generate Bar Chart
```http
GET /api/charts/bar?label_col=category&value_col=amount&top_n=20
```

### Data Governance

#### Promote to Governed View
```http
POST /api/dataset/promote/governed
Content-Type: application/json

{
  "purpose": "Analysis of customer behavior patterns for Q4 2023"
}
```

#### Create Archive
```http
POST /api/archive/create
```

#### Create Snapshot
```http
GET /api/dataset/snapshot?label=experiment_results
```

### MySQL Database Operations

#### Get MySQL Status
```http
GET /api/mysql/status
```

Response:
```json
{
  "mysql_available": true,
  "current_data_source": "memory",
  "current_dataset_id": null
}
```

#### List MySQL Datasets
```http
GET /api/mysql/datasets
```

Response:
```json
[
  {
    "id": 1,
    "name": "sales_data",
    "description": "Monthly sales analysis",
    "rows": 1500,
    "columns": 8,
    "numeric_columns": 5,
    "missing_values": 23,
    "source_type": "upload",
    "created_at": "2025-08-25T10:00:00",
    "updated_at": "2025-08-25T10:00:00"
  }
]
```

#### Create Dataset from Memory
```http
POST /api/mysql/datasets
Content-Type: application/json

{
  "name": "processed_sales",
  "description": "Sales data with calculated metrics"
}
```

#### Load Dataset to Memory
```http
POST /api/mysql/datasets/1/load
```

#### Get Dataset Data
```http
GET /api/mysql/datasets/1/data?limit=1000
```

#### Update Dataset
```http
PUT /api/mysql/datasets/1
Content-Type: application/json

{
  "description": "Updated description"
}
```

#### Delete Dataset
```http
DELETE /api/mysql/datasets/1
```

### Utility Endpoints

#### Health Check
```http
GET /api/health
```

#### Command Suggestions
```http
GET /api/commands/suggestions?partial_command=mea
```

#### List Archives
```http
GET /api/archive/list
```

## Web Interface

The web interface provides a complete single-page application with:

### Navigation Sidebar
- Home, Explorer, Charts, Governed Views sections
- Clean, modern interface with responsive design

### Main Data Area
- **Dataset Preview**: Table display with first 100 rows shown
- **Mid Action Strip**: File upload, promotion buttons, snapshot creation
- **Bottom Tools**: Column filters and command execution

### Right Panel
- **Dataset Information**: Live statistics and metadata
- **Chart Display**: Interactive visualization results

### Key Interface Features
- File drag-and-drop upload
- Column search and multi-select
- Real-time command execution
- Chart generation with base64 image display
- Status messages for user feedback

## Data Processing Features

### Formula Engine

The application supports enhanced pandas expressions:

#### Column Name Handling
```python
# Automatic quoting for column names with spaces/special characters
"Sales Amount > 1000" → "`Sales Amount` > 1000"
```

#### Percentage Conversion
```python
# Convert percentage literals to fractions
"growth > 50%" → "growth > (50/100)"
```

#### Median Injection
```python
# Replace median() calls with actual values
"value > median(price)" → "value > 149.99"
```

#### Supported Operations
- **Column Creation**: `new_col = col1 + col2`
- **Filtering**: `value >= 100`
- **Mathematical Functions**: `abs()`, `round()`, `sqrt()`, `clip()`
- **Statistical Functions**: `mean()`, `std()`, `min()`, `max()`
- **Boolean Operations**: `&`, `|`, `~`
- **Comparison Operators**: `>`, `<`, `>=`, `<=`, `==`, `!=`

### Data Type Inference

Automatic numeric conversion applied when:
- Column contains ≥70% numeric values after comma removal
- Handles common formatting issues (commas in numbers)
- Preserves original data when conversion fails

### Multi-file Processing

When uploading multiple CSV files:
- Outer join concatenation preserves all columns
- Missing columns filled with NaN values
- Maintains data integrity across different file structures

## Architecture

### Core Components

#### DataManager Class
- Centralized data state management
- **MySQL/CSV hybrid mode switching**
- **Database-aware data loading and persistence**
- Thread-safe operations
- Automatic summary generation
- Lineage tracking integration

#### Database Layer (database.py)
- **SQLAlchemy ORM models**: Dataset, GovernedView, DataOperation, ProjectSnapshot
- **DatabaseManager**: Connection handling, table operations
- **DatasetCRUD**: Full CRUD operations for datasets
- **Dynamic table creation**: Automatic schema generation for CSV data
- **Connection pooling**: Production-ready database connections

#### Helper Functions
- `apply_command()`: Formula processing engine
- `auto_quote()`: Column name sanitization
- `export_governed_csv()`: Governance workflow
- Chart generation functions with matplotlib backend

#### API Structure
- RESTful endpoints with proper HTTP status codes
- **30+ endpoints including MySQL-specific routes**
- Pydantic models for request/response validation
- Comprehensive error handling
- CORS support for web interface

### File Structure
```
├── main.py                 # FastAPI server application
├── database.py            # MySQL integration and ORM models
├── .env                   # MySQL configuration
├── templates/
│   └── index.html         # Web interface template
├── static/                # Static assets (CSS, JS, images)
├── uploads/               # Temporary CSV uploads
├── governed_views/        # Exported governed datasets
├── archives/              # ZIP archives of projects
├── projects/              # Snapshot CSV files
└── requirements.txt       # Python dependencies
```

### Dependencies

**Core Framework:**
- FastAPI: Web framework and API
- Uvicorn: ASGI server
- Jinja2: Template rendering

**Data Processing:**
- Pandas: DataFrame operations
- NumPy: Numerical computing
- Python-multipart: File upload handling

**Database Integration:**
- SQLAlchemy: ORM and database toolkit
- PyMySQL: MySQL database connector
- Python-dotenv: Environment variable management

**Visualization:**
- Matplotlib: Chart generation (Agg backend)
- Seaborn: Statistical plotting

## Testing

The server has been thoroughly tested with both CSV and MySQL functionality:

### Tested Functionality ✅
**CSV Operations:**
- CSV upload and type inference
- Multi-file upload and concatenation
- Data filtering and command execution
- Correlation chart generation
- Governed view creation with lineage

**MySQL Integration:**
- Database connection and table creation
- Dataset CRUD operations (Create, Read, Update, Delete)
- CSV to MySQL data persistence
- Memory to database data transfers
- Dynamic table generation for varied schemas
- Hybrid mode switching (CSV ↔ MySQL)

**Web Interface:**
- API endpoint functionality
- Health check endpoint
- Interactive web interface
- API documentation generation

### Test Results
```bash
# Server startup with MySQL
✅ Server starts on http://0.0.0.0:8000
✅ MySQL connection established
✅ Database tables created successfully

# MySQL Status
✅ GET /api/mysql/status → {"mysql_available":true,"current_data_source":"memory"}

# Dataset Management
✅ POST /api/dataset/upload → "Successfully loaded test_data.csv with 5 rows and 5 columns"
✅ POST /api/mysql/datasets → Dataset saved to MySQL with ID 1
✅ GET /api/mysql/datasets → List of all MySQL datasets
✅ POST /api/mysql/datasets/1/load → "Dataset loaded into memory successfully"
✅ GET /api/mysql/datasets/1/data → JSON data from MySQL

# Data Transformations
✅ POST /api/dataset/command → "Derived column: salary_bonus"
✅ POST /api/mysql/datasets → Transformed data saved as new dataset

# Chart generation
✅ GET /api/charts/correlation → Base64 encoded PNG chart

# Health check
✅ GET /api/health → {"status":"healthy","version":"1.0.0"}

# Web interface
✅ GET / → Full HTML page with interactive interface
```

## Known Issues

### Fixed Issues ✅
- All core functionality from desktop app successfully ported
- Chart generation works with matplotlib Agg backend
- File upload handles multipart/form-data correctly
- Data type inference matches original logic
- Formula engine preserves all original features

### Minor Limitations
- **Row Preview**: Limited to 1000 rows for performance (configurable)
- **Chart Display**: Charts served as base64 images (standard web practice)
- **File Size**: No explicit limits set (depends on server configuration)

### Not Implemented (As per original scope)
- **Real-time Collaboration**: Single-user sessions
- **User Authentication**: Open access (add reverse proxy if needed)
- **Advanced Visualizations**: Focuses on core chart types from original app
- **Data Versioning**: Simple timestamp-based dataset management
- **Advanced SQL Queries**: Uses pandas for complex operations

## Deployment Considerations

### Production Deployment
```bash
# Install production ASGI server
pip install gunicorn

# Run with gunicorn
gunicorn main:app -w 4 -k uvicorn.workers.UnicornWorker --bind 0.0.0.0:8000

# Or use uvicorn directly
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```

### Environment Variables
```bash
# Application settings
export HOST=0.0.0.0
export PORT=8000
export LOG_LEVEL=info

# MySQL Configuration (or use .env file)
export MYSQL_HOST=localhost
export MYSQL_USER=root
export MYSQL_PASSWORD=your_password
export MYSQL_DATABASE=hmai
export MYSQL_PORT=3306
```

### Security Considerations
- **Secure MySQL credentials** in production (use .env file, not command line)
- Add authentication middleware if needed
- Configure reverse proxy (nginx/Apache) for production
- Set up HTTPS termination
- **Configure MySQL firewall rules** for network security
- Consider file upload size limits
- Implement rate limiting if required
- **Regular database backups** for data protection

## Support

For issues or questions:
1. Check the API documentation at `/docs`
2. Verify server logs for error details
3. **Test MySQL connection**: `GET /api/mysql/status`
4. Ensure all dependencies are installed correctly
5. **Verify .env configuration** for database settings
6. Test with basic CSV upload first, then try MySQL operations

The application successfully provides both CSV file analysis and persistent MySQL database storage, combining the flexibility of file-based processing with the power of enterprise database management.