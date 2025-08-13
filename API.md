# DataCanvas API Testing Guide

This document provides comprehensive testing instructions for all API endpoints.

## Prerequisites

Start the server:
```bash
python main.py --port 8000
```

## Test Suite

### 1. Health Check
```bash
curl -X GET "http://localhost:8000/api/health"
```

**Expected Response:**
```json
{
  "status": "healthy",
  "version": "1.0.0"
}
```

### 2. Dataset Information (Empty State)
```bash
curl -X GET "http://localhost:8000/api/dataset/info"
```

**Expected Response:**
```json
{
  "rows": 0,
  "columns": 0,
  "numeric_columns": 0,
  "missing_values": 0,
  "dtypes": {},
  "current_section": "Home",
  "message": "No data loaded. You are in: Home"
}
```

### 3. Upload CSV File
```bash
curl -X POST "http://localhost:8000/api/dataset/upload" \
  -F "file=@uploads/demo.csv"
```

**Expected Response:**
```json
{
  "message": "Successfully loaded demo.csv with 1000 rows and 38 columns"
}
```

### 4. Dataset Information (After Upload)
```bash
curl -X GET "http://localhost:8000/api/dataset/info"
```

**Expected Response:**
```json
{
  "rows": 1000,
  "columns": 38,
  "numeric_columns": 29,
  "missing_values": 166,
  "dtypes": {
    "int64": 27,
    "object": 9,
    "float64": 2
  },
  "current_section": "Home",
  "message": "Data loaded successfully. You are in: Home"
}
```

### 5. Get Dataset Preview
```bash
curl -X GET "http://localhost:8000/api/dataset/data" | jq '.columns | length'
```

**Expected Output:** `38` (number of columns)

### 6. Get Column Information
```bash
curl -X GET "http://localhost:8000/api/dataset/columns" | jq '.columns[0]'
```

**Expected Response:**
```json
{
  "name": "clpr_id",
  "type": "int64"
}
```

### 7. Execute Formula Command - Create New Column
```bash
curl -X POST "http://localhost:8000/api/dataset/command" \
  -H "Content-Type: application/json" \
  -d '{"command": "cpu_total = RRS3CWPU + RRS3CFPU"}'
```

**Expected Response:**
```json
{
  "message": "Derived column: cpu_total"
}
```

### 8. Execute Filter Command
```bash
curl -X POST "http://localhost:8000/api/dataset/command" \
  -H "Content-Type: application/json" \
  -d '{"command": "RRS3CCUR == 99"}'
```

**Expected Response:**
```json
{
  "message": "Filtered data successfully."
}
```

### 9. Column Filtering
```bash
curl -X POST "http://localhost:8000/api/dataset/filter/columns" \
  -H "Content-Type: application/json" \
  -d '{
    "columns": ["clpr_id", "TIMESTAMP", "RRS3CWPU", "RRS3CFPU"],
    "show_only": false
  }'
```

**Expected Response:**
```json
{
  "message": "Filtered to 4 columns"
}
```

### 10. Generate Correlation Heatmap
```bash
curl -X GET "http://localhost:8000/api/charts/correlation" | jq '.message'
```

**Expected Output:** `"Correlation chart generated"`

### 11. Generate Scatter Plot
```bash
curl -X GET "http://localhost:8000/api/charts/scatter?x_col=RRS3CWPU&y_col=RRS3CFPU" | jq '.message'
```

**Expected Output:** `"Scatter chart generated: RRS3CWPU vs RRS3CFPU"`

### 12. Generate Bar Chart
```bash
curl -X GET "http://localhost:8000/api/charts/bar?label_col=clpr_id&value_col=RRS3CWPU&top_n=10" | jq '.message'
```

**Expected Output:** `"Bar chart generated: Top 10 by RRS3CWPU"`

### 13. Command Suggestions
```bash
curl -X GET "http://localhost:8000/api/commands/suggestions?partial_command=mean" | jq '.suggestions'
```

**Expected Output:** Array containing `"mean("`

### 14. Create Snapshot
```bash
curl -X GET "http://localhost:8000/api/dataset/snapshot?label=test_snapshot" | jq '.message'
```

**Expected Output:** `"Snapshot saved: projects/test_snapshot_YYYYMMDD_HHMMSS.csv"`

### 15. Promote to Governed View
```bash
curl -X POST "http://localhost:8000/api/dataset/promote/governed" \
  -H "Content-Type: application/json" \
  -d '{"purpose": "Test dataset for API validation with sample system metrics data"}'
```

**Expected Response:**
```json
{
  "message": "Governed view created: governed_views/view_YYYYMMDD_HHMMSS"
}
```

### 16. Create Archive
```bash
curl -X POST "http://localhost:8000/api/archive/create" | jq '.message'
```

**Expected Output:** `"Archive created: archives/DataCanvas_Archive_YYYYMMDD_HHMMSS.zip"`

### 17. List Archives
```bash
curl -X GET "http://localhost:8000/api/archive/list" | jq '.archives | length'
```

**Expected Output:** Number greater than 0

### 18. Test Web Interface
```bash
curl -X GET "http://localhost:8000/" | grep -o "<title>.*</title>"
```

**Expected Output:** `<title>DataCanvas Web</title>`

## Advanced Testing Scenarios

### Multi-file Upload Test
Create test CSV files and upload as folder:
```bash
# Create test files (if needed)
echo "id,value" > test1.csv
echo "1,100" >> test1.csv
echo "2,200" >> test1.csv

echo "id,amount" > test2.csv
echo "3,300" >> test2.csv
echo "4,400" >> test2.csv

# Upload multiple files
curl -X POST "http://localhost:8000/api/dataset/upload/folder" \
  -F "files=@test1.csv" \
  -F "files=@test2.csv"
```

### Error Handling Tests

#### Invalid File Upload
```bash
curl -X POST "http://localhost:8000/api/dataset/upload" \
  -F "file=@README.md"
```
**Expected:** HTTP 400 with error message about file type

#### Command with No Data
```bash
# First clear data by uploading empty dataset
curl -X POST "http://localhost:8000/api/dataset/command" \
  -H "Content-Type: application/json" \
  -d '{"command": "test = 1"}'
```
**Expected:** HTTP 400 with "No data loaded" message

#### Invalid Chart Request
```bash
curl -X GET "http://localhost:8000/api/charts/scatter?x_col=nonexistent&y_col=also_nonexistent"
```
**Expected:** HTTP 400 with column not found message

### Formula Engine Testing

#### Percentage Conversion
```bash
curl -X POST "http://localhost:8000/api/dataset/command" \
  -H "Content-Type: application/json" \
  -d '{"command": "high_cpu = RRS3CWPU > 50%"}'
```

#### Column Name with Spaces (if available)
```bash
curl -X POST "http://localhost:8000/api/dataset/command" \
  -H "Content-Type: application/json" \
  -d '{"command": "new_col = abs(RRS3CWPU - RRS3CFPU)"}'
```

#### Median Function
```bash
curl -X POST "http://localhost:8000/api/dataset/command" \
  -H "Content-Type: application/json" \
  -d '{"command": "above_median = RRS3CWPU > median(RRS3CWPU)"}'
```

## Performance Testing

### Load Testing with Apache Bench
```bash
# Test health endpoint
ab -n 1000 -c 10 http://localhost:8000/api/health

# Test dataset info endpoint  
ab -n 100 -c 5 http://localhost:8000/api/dataset/info
```

### Memory Usage Monitoring
```bash
# Monitor server process
ps aux | grep "python main.py"
```

## Cleanup

After testing, clean up generated files:
```bash
rm -rf test1.csv test2.csv
rm -rf projects/test_snapshot_*
rm -rf governed_views/view_*
rm -rf archives/DataCanvas_Archive_*
```

## Automation Script

Create a test automation script:
```bash
#!/bin/bash
# test_api.sh

BASE_URL="http://localhost:8000"
UPLOAD_FILE="uploads/demo.csv"

echo "Testing DataCanvas API..."

# Health check
echo "1. Health check"
curl -s "$BASE_URL/api/health" | jq '.'

# Upload file
echo "2. Upload CSV"
curl -s -X POST "$BASE_URL/api/dataset/upload" -F "file=@$UPLOAD_FILE" | jq '.'

# Get info
echo "3. Dataset info"
curl -s "$BASE_URL/api/dataset/info" | jq '.'

# Generate chart
echo "4. Generate correlation chart"
curl -s "$BASE_URL/api/charts/correlation" | jq '.message'

echo "API testing complete!"
```

Make executable and run:
```bash
chmod +x test_api.sh
./test_api.sh
```