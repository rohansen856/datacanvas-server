#!/usr/bin/env python3
"""
DataCanvas FastAPI Server
Pure web-based version of the DataCanvas data analysis application with MySQL support.
Supports both CSV file operations and MySQL database integration.
"""

import os
import sys
import re
import json
import zipfile
import hashlib
import warnings
import base64
import io
from datetime import datetime
from typing import List, Dict, Any, Optional, Union

import pandas as pd
import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, File, UploadFile, Query, Request, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.orm import Session
from dotenv import load_dotenv

# Visualization libraries
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend for web
import matplotlib.pyplot as plt
import seaborn as sns

# Database imports
from database import (
    db_manager, dataset_crud, DatabaseManager, DatasetCRUD,
    Dataset, GovernedView, DataOperation, ProjectSnapshot
)

# Load environment variables
load_dotenv()

# Suppress pandas warnings
warnings.filterwarnings("ignore", category=pd.errors.DtypeWarning)

# Create required directories
for directory in ["governed_views", "archives", "projects", "uploads", "static"]:
    os.makedirs(directory, exist_ok=True)

# ======================================================================================
# Enhanced Data Manager with MySQL Support
# ======================================================================================
class DataManager:
    def __init__(self):
        self._df = pd.DataFrame()
        self._current_section = "Home"
        self._lineage = {"source": "", "notes": ""}
        self._current_dataset_id = None
        self._data_source = "memory"  # "memory" or "mysql"
        self._mysql_available = False
        
        # Test MySQL connection
        try:
            self._mysql_available = db_manager.test_connection()
            if self._mysql_available:
                db_manager.init_db()
                print("✅ MySQL connection established")
        except Exception as e:
            print(f"⚠️ MySQL not available: {e}")
            print("📝 Fallback to CSV-only mode")

    @property
    def df(self) -> pd.DataFrame:
        return self._df

    @df.setter
    def df(self, value: pd.DataFrame):
        if isinstance(value, pd.DataFrame):
            self._df = value.copy()
        else:
            self._df = pd.DataFrame()

    def set_section(self, name: str):
        self._current_section = name

    def get_section(self) -> str:
        return self._current_section

    def set_lineage(self, **kwargs):
        self._lineage.update(kwargs)

    def get_lineage(self) -> Dict[str, Any]:
        return dict(self._lineage)

    def get_summary(self) -> Dict[str, Any]:
        df = self._df
        if df is None or df.empty:
            return {
                "rows": 0,
                "columns": 0,
                "numeric_columns": 0,
                "missing_values": 0,
                "dtypes": {},
                "current_section": self._current_section,
                "message": f"No data loaded. You are in: {self._current_section}"
            }

        dtypes_counts = df.dtypes.astype(str).value_counts().to_dict()
        numeric_df = df.select_dtypes(include="number")
        
        return {
            "rows": len(df),
            "columns": len(df.columns),
            "numeric_columns": len(numeric_df.columns),
            "missing_values": int(numeric_df.isna().sum().sum()) if not numeric_df.empty else 0,
            "dtypes": dtypes_counts,
            "current_section": self._current_section,
            "data_source": self._data_source,
            "mysql_available": self._mysql_available,
            "current_dataset_id": self._current_dataset_id,
            "message": f"Data loaded successfully. You are in: {self._current_section}"
        }
    
    # MySQL-specific methods
    def is_mysql_available(self) -> bool:
        """Check if MySQL is available."""
        return self._mysql_available
    
    def set_mysql_mode(self, dataset_id: int):
        """Switch to MySQL mode with specific dataset."""
        self._data_source = "mysql"
        self._current_dataset_id = dataset_id
    
    def set_memory_mode(self):
        """Switch to memory/CSV mode."""
        self._data_source = "memory"
        self._current_dataset_id = None
    
    def load_from_mysql(self, dataset_id: int, db: Session, limit: Optional[int] = None) -> bool:
        """Load data from MySQL dataset."""
        if not self._mysql_available:
            return False
        
        try:
            df = dataset_crud.get_dataset_data(db, dataset_id, limit)
            if not df.empty:
                self._df = df
                self._current_dataset_id = dataset_id
                self._data_source = "mysql"
                return True
        except Exception as e:
            print(f"Error loading from MySQL: {e}")
        return False
    
    def save_to_mysql(self, db: Session, name: str, description: str = "") -> Optional[int]:
        """Save current DataFrame to MySQL as new dataset."""
        if not self._mysql_available or self._df.empty:
            return None
        
        try:
            dataset = dataset_crud.create_dataset(
                db=db,
                name=name,
                df=self._df,
                description=description,
                source_type="manual",
                source_info=self._lineage
            )
            if dataset:
                self._current_dataset_id = dataset.id
                self._data_source = "mysql"
                return dataset.id
        except Exception as e:
            print(f"Error saving to MySQL: {e}")
        return None

# Global data manager instance
data_manager = DataManager()

# ======================================================================================
# Helper Functions (from original app.py)
# ======================================================================================
_VALID_IDENT = re.compile(r"^[A-Za-z_]\w*$")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")

def _needs_quotes(name: str) -> bool:
    return not bool(_VALID_IDENT.match(name))

def auto_quote(expr: str, columns: List[str]) -> str:
    """Automatically quote column names that need it in expressions"""
    out = expr
    for col in sorted(columns, key=len, reverse=True):
        if _needs_quotes(col):
            out = re.sub(rf"(?<!`)({re.escape(col)})(?!`)", r"`\1`", out)
    return out

def percents_to_fractions(expr: str) -> str:
    """Convert percentage literals to fractions (e.g., '50%' -> '(50/100)')"""
    return _PERCENT.sub(lambda m: f"({m.group(1)}/100)", expr)

def inject_median(expr: str, df: pd.DataFrame) -> str:
    """Replace median(column_name) with actual median values"""
    def substitute_median(match):
        col = match.group(1).strip()
        if col in df.columns:
            try:
                val = pd.to_numeric(df[col], errors="coerce").median(skipna=True)
                return str(float(val))
            except Exception:
                return match.group(0)
        return match.group(0)
    
    return re.sub(r"\bmedian\s*\(\s*([A-Za-z_]\w*)\s*\)", substitute_median, expr, flags=re.I)

def apply_command(df: pd.DataFrame, cmd: str) -> tuple[pd.DataFrame, str]:
    """Apply a pandas command/formula to the DataFrame"""
    if df is None or df.empty:
        return df, "No data."
    
    expr = cmd.strip()
    if not expr:
        return df, "Empty command."
    
    # Preprocess the expression
    expr = percents_to_fractions(expr)
    expr = auto_quote(expr, list(df.columns))
    expr = inject_median(expr, df)
    
    # Handle assignment (new column creation)
    if "=" in expr:
        try:
            new_col, rhs = [x.strip() for x in expr.split("=", 1)]
            result_df = df.copy()
            result_df[new_col] = result_df.eval(rhs)
            return result_df, f"Derived column: {new_col}"
        except Exception as e:
            return df, f"Derive error: {e}"
    
    # Handle filtering
    try:
        mask = df.eval(expr)
        if mask.dtype != bool:
            return df, "Filter expression did not evaluate to boolean."
        return df[mask].copy(), "Filtered data successfully."
    except Exception as e:
        try:
            return df.query(expr, engine="python").copy(), "Filtered data successfully."
        except Exception as e2:
            return df, f"Filter error: {e} | {e2}"

def sha256_file(path: str) -> str:
    """Calculate SHA256 hash of a file"""
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            hasher.update(chunk)
    return hasher.hexdigest()

def export_governed_csv(df: pd.DataFrame, purpose: str, lineage: Dict[str, Any]) -> str:
    """Export a DataFrame as a governed view with lineage tracking"""
    if df is None or df.empty:
        raise ValueError("No data to export.")
    if not purpose or len(purpose.strip()) < 10:
        raise ValueError("Purpose must be at least 10 characters.")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    view_dir = os.path.join("governed_views", f"view_{timestamp}")
    os.makedirs(view_dir, exist_ok=True)
    
    # Save dataset
    data_path = os.path.join(view_dir, "dataset.csv")
    df.to_csv(data_path, index=False)
    
    # Save purpose and lineage
    purpose_content = purpose.strip() + "\n\n--- Lineage ---\n" + json.dumps(lineage or {}, indent=2, default=str)
    with open(os.path.join(view_dir, "purpose.txt"), "w", encoding="utf-8") as f:
        f.write(purpose_content)
    
    # Calculate and save hash
    digest = sha256_file(data_path)
    with open(os.path.join(view_dir, "hash.sha256"), "w") as f:
        f.write(digest)
    
    # Update manifest
    manifest_path = os.path.join("governed_views", "export_manifest.json")
    manifest = []
    if os.path.exists(manifest_path):
        with open(manifest_path, "r") as f:
            manifest = json.load(f)
    
    manifest.append({
        "timestamp": timestamp,
        "file": data_path,
        "hash": digest,
        "purpose": purpose,
        "lineage": lineage,
        "format": "csv"
    })
    
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2, default=str)
    
    return view_dir

def archive_governed() -> str:
    """Create a ZIP archive of all governed views"""
    if not os.path.exists("governed_views"):
        raise FileNotFoundError("No governed_views directory.")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = os.path.join("archives", f"DataCanvas_Archive_{timestamp}.zip")
    
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for root, dirs, files in os.walk("governed_views"):
            for file in files:
                file_path = os.path.join(root, file)
                archive_name = os.path.relpath(file_path, start="governed_views")
                zip_file.write(file_path, archive_name)
    
    return zip_path

def save_snapshot(df: pd.DataFrame, label: str) -> str:
    """Save a snapshot of the current DataFrame"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = os.path.join("projects", f"{label}_{timestamp}.csv")
    df.to_csv(filename, index=False)
    return filename

# ======================================================================================
# Chart Generation Functions
# ======================================================================================
def create_correlation_chart(df: pd.DataFrame) -> str:
    """Create a correlation heatmap and return as base64 string"""
    numeric_df = df.select_dtypes(include="number")
    if numeric_df.empty:
        raise ValueError("No numeric columns available for correlation analysis")
    
    # Limit to top 10 columns by variance to avoid overcrowded plots
    if len(numeric_df.columns) > 10:
        variance = numeric_df.var().sort_values(ascending=False)
        top_cols = variance.head(10).index.tolist()
        numeric_df = numeric_df[top_cols]
    
    plt.figure(figsize=(10, 8))
    correlation = numeric_df.corr()
    
    mask = np.triu(np.ones_like(correlation, dtype=bool))
    sns.heatmap(correlation, mask=mask, annot=True, cmap='coolwarm', center=0,
                square=True, linewidths=0.5, cbar_kws={"shrink": 0.8})
    
    plt.title("Correlation Heatmap")
    plt.tight_layout()
    
    # Convert to base64
    buffer = io.BytesIO()
    plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
    buffer.seek(0)
    image_base64 = base64.b64encode(buffer.getvalue()).decode()
    plt.close()
    
    return image_base64

def create_scatter_chart(df: pd.DataFrame, x_col: str, y_col: str) -> str:
    """Create a scatter plot and return as base64 string"""
    if df.empty or x_col not in df.columns or y_col not in df.columns:
        raise ValueError(f"Columns {x_col} or {y_col} not found")
    
    plt.figure(figsize=(10, 6))
    plt.scatter(df[x_col], df[y_col], alpha=0.6)
    plt.xlabel(x_col)
    plt.ylabel(y_col)
    plt.title(f"Scatter Plot: {x_col} vs {y_col}")
    plt.tight_layout()
    
    buffer = io.BytesIO()
    plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
    buffer.seek(0)
    image_base64 = base64.b64encode(buffer.getvalue()).decode()
    plt.close()
    
    return image_base64

def create_bar_chart(df: pd.DataFrame, label_col: str, value_col: str, top_n: int = 20) -> str:
    """Create a bar chart and return as base64 string"""
    if df.empty or label_col not in df.columns or value_col not in df.columns:
        raise ValueError(f"Columns {label_col} or {value_col} not found")
    
    # Get top N values
    top_data = df[[label_col, value_col]].dropna().nlargest(top_n, value_col)
    
    plt.figure(figsize=(12, 6))
    plt.bar(range(len(top_data)), top_data[value_col])
    plt.xlabel(label_col)
    plt.ylabel(value_col)
    plt.title(f"Top {top_n} by {value_col}")
    plt.xticks(range(len(top_data)), top_data[label_col].astype(str), rotation=45, ha='right')
    plt.tight_layout()
    
    buffer = io.BytesIO()
    plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
    buffer.seek(0)
    image_base64 = base64.b64encode(buffer.getvalue()).decode()
    plt.close()
    
    return image_base64

# ======================================================================================
# Pydantic Models
# ======================================================================================
class ColumnFilterRequest(BaseModel):
    columns: List[str]
    show_only: bool = False

class CommandRequest(BaseModel):
    command: str

class GovernedPromotionRequest(BaseModel):
    purpose: str

class ColumnInfo(BaseModel):
    name: str
    type: str

class DatasetInfo(BaseModel):
    rows: int
    columns: int
    numeric_columns: int
    missing_values: int
    dtypes: Dict[str, int]
    current_section: str
    message: str

class DataResponse(BaseModel):
    columns: List[str]
    data: List[Dict[str, Any]]

class ChartResponse(BaseModel):
    chart: str
    message: str

# MySQL-specific models
class DatasetCreateRequest(BaseModel):
    name: str
    description: Optional[str] = ""

class DatasetUpdateRequest(BaseModel):
    description: Optional[str] = None

class DatasetListResponse(BaseModel):
    id: int
    name: str
    description: str
    rows: int
    columns: int
    numeric_columns: int
    missing_values: int
    source_type: str
    created_at: datetime
    updated_at: datetime

class DatasetDetailResponse(BaseModel):
    id: int
    name: str
    description: str
    table_name: str
    rows: int
    columns: int
    numeric_columns: int
    missing_values: int
    dtypes_info: Dict[str, Any]
    source_type: str
    source_info: Dict[str, Any]
    created_at: datetime
    updated_at: datetime
    is_active: bool

# ======================================================================================
# Database Dependency
# ======================================================================================
from typing import Generator

def get_db() -> Generator[Session, None, None]:
    """Dependency to get database session."""
    db = db_manager.SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ======================================================================================
# FastAPI Application
# ======================================================================================
app = FastAPI(
    title="DataCanvas Web Server",
    description="Web-based data analysis application with MySQL support",
    version="2.0.0"
)

# Mount static files
app.mount("/static", StaticFiles(directory="static"), name="static")

# Setup templates
templates = Jinja2Templates(directory="templates")

# ======================================================================================
# Web Routes
# ======================================================================================
@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """Serve the main web interface"""
    return templates.TemplateResponse("index.html", {"request": request})

# ======================================================================================
# Dataset API Endpoints
# ======================================================================================
@app.get("/api/dataset/info", response_model=DatasetInfo)
async def get_dataset_info():
    """Get summary information about the current dataset"""
    return data_manager.get_summary()

@app.get("/api/dataset/data", response_model=DataResponse)
async def get_dataset_data():
    """Get the current dataset (limited to first 1000 rows for performance)"""
    df = data_manager.df
    if df.empty:
        return DataResponse(columns=[], data=[])
    
    # Limit to first 1000 rows for web display
    preview_df = df.head(1000)
    data_records = preview_df.to_dict('records')
    
    return DataResponse(
        columns=df.columns.tolist(),
        data=data_records
    )

@app.get("/api/dataset/columns")
async def get_dataset_columns():
    """Get information about dataset columns"""
    df = data_manager.df
    if df.empty:
        return {"columns": []}
    
    columns_info = []
    for col in df.columns:
        col_type = str(df[col].dtype)
        columns_info.append(ColumnInfo(name=col, type=col_type))
    
    return {"columns": columns_info}

@app.post("/api/dataset/upload")
async def upload_csv(file: UploadFile = File(...)):
    """Upload a single CSV file"""
    if not file.filename.lower().endswith('.csv'):
        raise HTTPException(status_code=400, detail="Only CSV files are allowed")
    
    try:
        # Save uploaded file
        file_path = os.path.join("uploads", file.filename)
        with open(file_path, "wb") as buffer:
            content = await file.read()
            buffer.write(content)
        
        # Load CSV with the same logic as the desktop app
        df = pd.read_csv(file_path, low_memory=False, dtype=str)
        
        # Apply numeric type inference (matching original logic)
        for col in df.columns:
            series_str = df[col].astype(str).str.replace(",", "", regex=False)
            numeric_series = pd.to_numeric(series_str, errors="coerce")
            if numeric_series.notna().mean() > 0.7:  # If >70% are numeric
                df[col] = numeric_series
        
        data_manager.df = df
        data_manager.set_lineage(source=os.path.basename(file.filename))
        
        return {"message": f"Successfully loaded {file.filename} with {len(df)} rows and {len(df.columns)} columns"}
        
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to load CSV: {str(e)}")

@app.post("/api/dataset/upload/folder")
async def upload_csv_folder(files: List[UploadFile] = File(...)):
    """Upload multiple CSV files and merge them"""
    csv_files = [f for f in files if f.filename.lower().endswith('.csv')]
    
    if not csv_files:
        raise HTTPException(status_code=400, detail="No CSV files found")
    
    try:
        frames = []
        sources = []
        
        for file in csv_files:
            # Save file
            file_path = os.path.join("uploads", file.filename)
            with open(file_path, "wb") as buffer:
                content = await file.read()
                buffer.write(content)
            
            # Load and process CSV
            df = pd.read_csv(file_path, low_memory=False, dtype=str)
            
            # Apply numeric type inference
            for col in df.columns:
                series_str = df[col].astype(str).str.replace(",", "", regex=False)
                numeric_series = pd.to_numeric(series_str, errors="coerce")
                if numeric_series.notna().mean() > 0.7:
                    df[col] = numeric_series
            
            frames.append(df)
            sources.append(os.path.basename(file.filename))
        
        # Concatenate all DataFrames (outer join style)
        combined_df = pd.concat(frames, ignore_index=True, sort=False)
        data_manager.df = combined_df
        data_manager.set_lineage(source="; ".join(sources[:6]) + (" ..." if len(sources) > 6 else ""))
        
        return {
            "message": f"Loaded {len(csv_files)} CSV files. Combined dataset has {len(combined_df)} rows and {len(combined_df.columns)} columns"
        }
        
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to load CSV folder: {str(e)}")

@app.post("/api/dataset/filter/columns")
async def filter_columns(request: ColumnFilterRequest):
    """Filter dataset to show only selected columns"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    if not request.columns:
        raise HTTPException(status_code=400, detail="No columns selected")
    
    # Check if all requested columns exist
    missing_cols = [col for col in request.columns if col not in df.columns]
    if missing_cols:
        raise HTTPException(status_code=400, detail=f"Columns not found: {missing_cols}")
    
    try:
        filtered_df = df[request.columns].copy()
        data_manager.df = filtered_df
        return {"message": f"Filtered to {len(request.columns)} columns"}
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to filter columns: {str(e)}")

@app.post("/api/dataset/command")
async def execute_command(request: CommandRequest):
    """Execute a pandas command/formula on the dataset"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    try:
        result_df, message = apply_command(df, request.command)
        data_manager.df = result_df
        return {"message": message}
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Command failed: {str(e)}")

@app.post("/api/dataset/promote/governed")
async def promote_to_governed(request: GovernedPromotionRequest):
    """Promote current dataset to a governed view"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data to export")
    
    try:
        view_dir = export_governed_csv(df, request.purpose, data_manager.get_lineage())
        return {"message": f"Governed view created: {view_dir}"}
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to create governed view: {str(e)}")

@app.get("/api/dataset/snapshot")
async def create_snapshot(label: str = Query(..., min_length=1)):
    """Create a snapshot of the current dataset"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data to save")
    
    try:
        file_path = save_snapshot(df, label)
        return {"message": f"Snapshot saved: {file_path}"}
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to save snapshot: {str(e)}")

# ======================================================================================
# Chart API Endpoints
# ======================================================================================
@app.get("/api/charts/correlation", response_model=ChartResponse)
async def get_correlation_chart():
    """Generate a correlation heatmap chart"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    try:
        chart_b64 = create_correlation_chart(df)
        return ChartResponse(chart=chart_b64, message="Correlation chart generated")
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to generate chart: {str(e)}")

@app.get("/api/charts/scatter", response_model=ChartResponse)
async def get_scatter_chart(x_col: str = Query(...), y_col: str = Query(...)):
    """Generate a scatter plot chart"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    try:
        chart_b64 = create_scatter_chart(df, x_col, y_col)
        return ChartResponse(chart=chart_b64, message=f"Scatter chart generated: {x_col} vs {y_col}")
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to generate chart: {str(e)}")

@app.get("/api/charts/bar", response_model=ChartResponse)
async def get_bar_chart(
    label_col: str = Query(...),
    value_col: str = Query(...),
    top_n: int = Query(20, ge=1, le=100)
):
    """Generate a bar chart"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    try:
        chart_b64 = create_bar_chart(df, label_col, value_col, top_n)
        return ChartResponse(chart=chart_b64, message=f"Bar chart generated: Top {top_n} by {value_col}")
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to generate chart: {str(e)}")

# ======================================================================================
# Archive API Endpoints
# ======================================================================================
@app.post("/api/archive/create")
async def create_archive():
    """Create an archive of all governed views"""
    try:
        archive_path = archive_governed()
        return {"message": f"Archive created: {archive_path}"}
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to create archive: {str(e)}")

@app.get("/api/archive/list")
async def list_archives():
    """List all available archives"""
    archives_dir = "archives"
    if not os.path.exists(archives_dir):
        return {"archives": []}
    
    archives = []
    for filename in os.listdir(archives_dir):
        if filename.endswith('.zip'):
            file_path = os.path.join(archives_dir, filename)
            stat = os.stat(file_path)
            archives.append({
                "filename": filename,
                "size": stat.st_size,
                "created": datetime.fromtimestamp(stat.st_ctime).isoformat()
            })
    
    return {"archives": sorted(archives, key=lambda x: x["created"], reverse=True)}

# ======================================================================================
# Utility API Endpoints
# ======================================================================================
@app.get("/api/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "version": "1.0.0"}

@app.get("/api/commands/suggestions")
async def get_command_suggestions(partial_command: str = Query("", min_length=0)):
    """Get command suggestions for autocomplete"""
    df = data_manager.df
    suggestions = []
    
    if not df.empty:
        # Column names
        column_suggestions = [f"`{col}`" if _needs_quotes(col) else col for col in df.columns]
        suggestions.extend(column_suggestions)
        
        # Function suggestions
        function_suggestions = [
            "mean(", "median(", "std(", "min(", "max(", "sum(", 
            "abs(", "round(", "sqrt(", "clip(", "len(", "count()"
        ]
        suggestions.extend(function_suggestions)
        
        # Filter relevant suggestions
        if partial_command:
            partial_lower = partial_command.lower()
            suggestions = [s for s in suggestions if partial_lower in s.lower()]
    
    return {"suggestions": suggestions[:20]}  # Limit to 20 suggestions

# ======================================================================================
# MySQL Database API Endpoints
# ======================================================================================

@app.get("/api/mysql/status")
async def get_mysql_status():
    """Get MySQL connection status"""
    return {
        "mysql_available": data_manager.is_mysql_available(),
        "current_data_source": data_manager._data_source,
        "current_dataset_id": data_manager._current_dataset_id
    }

@app.get("/api/mysql/datasets", response_model=List[DatasetListResponse])
async def list_datasets(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """List all datasets in MySQL"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    try:
        datasets = dataset_crud.list_datasets(db, skip=skip, limit=limit)
        return [
            DatasetListResponse(
                id=ds.id,
                name=ds.name,
                description=ds.description or "",
                rows=ds.rows,
                columns=ds.columns,
                numeric_columns=ds.numeric_columns,
                missing_values=ds.missing_values,
                source_type=ds.source_type,
                created_at=ds.created_at,
                updated_at=ds.updated_at
            )
            for ds in datasets
        ]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list datasets: {str(e)}")

@app.get("/api/mysql/datasets/{dataset_id}", response_model=DatasetDetailResponse)
async def get_dataset(dataset_id: int, db: Session = Depends(get_db)):
    """Get dataset details by ID"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    try:
        dataset = dataset_crud.get_dataset(db, dataset_id)
        if not dataset:
            raise HTTPException(status_code=404, detail="Dataset not found")
        
        return DatasetDetailResponse(
            id=dataset.id,
            name=dataset.name,
            description=dataset.description or "",
            table_name=dataset.table_name,
            rows=dataset.rows,
            columns=dataset.columns,
            numeric_columns=dataset.numeric_columns,
            missing_values=dataset.missing_values,
            dtypes_info=dataset.dtypes_info or {},
            source_type=dataset.source_type,
            source_info=dataset.source_info or {},
            created_at=dataset.created_at,
            updated_at=dataset.updated_at,
            is_active=dataset.is_active
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get dataset: {str(e)}")

@app.post("/api/mysql/datasets", response_model=DatasetDetailResponse)
async def create_dataset(request: DatasetCreateRequest, db: Session = Depends(get_db)):
    """Create new dataset from current data in memory"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data in memory to save")
    
    try:
        # Check if dataset name already exists
        existing = dataset_crud.get_dataset_by_name(db, request.name)
        if existing:
            raise HTTPException(status_code=400, detail="Dataset name already exists")
        
        dataset = dataset_crud.create_dataset(
            db=db,
            name=request.name,
            df=data_manager.df,
            description=request.description,
            source_type="manual",
            source_info=data_manager.get_lineage()
        )
        
        if not dataset:
            raise HTTPException(status_code=500, detail="Failed to create dataset")
        
        # Update data manager to use MySQL mode
        data_manager.set_mysql_mode(dataset.id)
        
        return DatasetDetailResponse(
            id=dataset.id,
            name=dataset.name,
            description=dataset.description or "",
            table_name=dataset.table_name,
            rows=dataset.rows,
            columns=dataset.columns,
            numeric_columns=dataset.numeric_columns,
            missing_values=dataset.missing_values,
            dtypes_info=dataset.dtypes_info or {},
            source_type=dataset.source_type,
            source_info=dataset.source_info or {},
            created_at=dataset.created_at,
            updated_at=dataset.updated_at,
            is_active=dataset.is_active
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create dataset: {str(e)}")

@app.put("/api/mysql/datasets/{dataset_id}", response_model=DatasetDetailResponse)
async def update_dataset(dataset_id: int, request: DatasetUpdateRequest, db: Session = Depends(get_db)):
    """Update dataset metadata"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    try:
        dataset = dataset_crud.update_dataset(
            db=db,
            dataset_id=dataset_id,
            description=request.description
        )
        
        if not dataset:
            raise HTTPException(status_code=404, detail="Dataset not found")
        
        return DatasetDetailResponse(
            id=dataset.id,
            name=dataset.name,
            description=dataset.description or "",
            table_name=dataset.table_name,
            rows=dataset.rows,
            columns=dataset.columns,
            numeric_columns=dataset.numeric_columns,
            missing_values=dataset.missing_values,
            dtypes_info=dataset.dtypes_info or {},
            source_type=dataset.source_type,
            source_info=dataset.source_info or {},
            created_at=dataset.created_at,
            updated_at=dataset.updated_at,
            is_active=dataset.is_active
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update dataset: {str(e)}")

@app.delete("/api/mysql/datasets/{dataset_id}")
async def delete_dataset(dataset_id: int, db: Session = Depends(get_db)):
    """Delete dataset (soft delete)"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    try:
        success = dataset_crud.delete_dataset(db, dataset_id)
        if not success:
            raise HTTPException(status_code=404, detail="Dataset not found")
        
        # If this was the current dataset, switch to memory mode
        if data_manager._current_dataset_id == dataset_id:
            data_manager.set_memory_mode()
        
        return {"message": "Dataset deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete dataset: {str(e)}")

@app.post("/api/mysql/datasets/{dataset_id}/load")
async def load_dataset(dataset_id: int, limit: Optional[int] = Query(None), db: Session = Depends(get_db)):
    """Load dataset from MySQL into memory for analysis"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    try:
        success = data_manager.load_from_mysql(dataset_id, db, limit)
        if not success:
            raise HTTPException(status_code=404, detail="Dataset not found or failed to load")
        
        return {"message": f"Dataset {dataset_id} loaded into memory successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to load dataset: {str(e)}")

@app.get("/api/mysql/datasets/{dataset_id}/data", response_model=DataResponse)
async def get_dataset_data(dataset_id: int, limit: Optional[int] = Query(1000), db: Session = Depends(get_db)):
    """Get data from MySQL dataset"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    try:
        df = dataset_crud.get_dataset_data(db, dataset_id, limit)
        if df.empty:
            return DataResponse(columns=[], data=[])
        
        return DataResponse(
            columns=df.columns.tolist(),
            data=df.to_dict('records')
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get dataset data: {str(e)}")

@app.post("/api/mysql/datasets/{dataset_id}/update-data")
async def update_dataset_data(dataset_id: int, db: Session = Depends(get_db)):
    """Update MySQL dataset with current memory data"""
    if not data_manager.is_mysql_available():
        raise HTTPException(status_code=503, detail="MySQL not available")
    
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data in memory to update")
    
    try:
        dataset = dataset_crud.update_dataset(
            db=db,
            dataset_id=dataset_id,
            df=data_manager.df
        )
        
        if not dataset:
            raise HTTPException(status_code=404, detail="Dataset not found")
        
        return {"message": f"Dataset {dataset_id} updated with current data"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update dataset data: {str(e)}")

# ======================================================================================
# Main entry point
# ======================================================================================
if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="DataCanvas FastAPI Server")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind to")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind to")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload")
    parser.add_argument("--log-level", default="info", help="Log level")
    
    args = parser.parse_args()
    
    print("=" * 80)
    print("DataCanvas Web Server with MySQL Support")
    print("=" * 80)
    print(f"Server starting on http://{args.host}:{args.port}")
    print("Access the web interface at http://localhost:8000")
    print("API documentation available at http://localhost:8000/docs")
    print("")
    if data_manager.is_mysql_available():
        print("✅ MySQL: Connected and ready")
        print("🗃️  Database features available:")
        print("   - Dataset storage and management")
        print("   - Data persistence across sessions")
        print("   - Advanced data operations")
    else:
        print("⚠️  MySQL: Not available (running in CSV-only mode)")
        print("📝 CSV features available:")
        print("   - File-based data processing")
        print("   - In-memory analysis")
        print("   - Session-based operations")
    print("=" * 80)
    
    uvicorn.run(
        "main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level
    )