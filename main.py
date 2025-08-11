#!/usr/bin/env python3
# DataCanvas – FastAPI Web Application – Version 02.00
# Converted from PySide6 GUI to web-based interface

import os
import json
import zipfile
import hashlib
import warnings
from datetime import datetime
from typing import Optional, List, Dict, Any
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend
import matplotlib.pyplot as plt
import seaborn as sns
import base64
from io import BytesIO
import re

from fastapi import FastAPI, File, UploadFile, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import uvicorn

warnings.filterwarnings("ignore", category=pd.errors.DtypeWarning)

# --------------------------------------------------------------------------------------
# Create directories
for d in ["governed_views", "archives", "projects", "uploads", "static", "templates"]:
    os.makedirs(d, exist_ok=True)

# ======================================================================================
# Data Models
# ======================================================================================
class DatasetInfo(BaseModel):
    rows: int
    columns: int
    dtypes: Dict[str, int]
    numeric_columns: int
    missing_values: int
    current_section: str

class CommandRequest(BaseModel):
    command: str

class PromoteRequest(BaseModel):
    purpose: str

class ColumnSelection(BaseModel):
    columns: List[str]
    show_only: bool = False

class RowFilter(BaseModel):
    start_row: int = 1
    end_row: int = 1000
    top_n_column: Optional[str] = None
    top_n_count: int = 100

# ======================================================================================
# Data Manager (Singleton)
# ======================================================================================
class DataManager:
    def __init__(self):
        self._df = pd.DataFrame()
        self._current_section = "Home"
        self._lineage = {"source": "", "notes": ""}
        self._heatmap_enabled = True

    @property
    def df(self) -> pd.DataFrame:
        return self._df

    @df.setter
    def df(self, value: pd.DataFrame):
        self._df = value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()

    def get_info(self) -> DatasetInfo:
        if self._df.empty:
            return DatasetInfo(
                rows=0, columns=0, dtypes={}, numeric_columns=0,
                missing_values=0, current_section=self._current_section
            )
        
        dtypes_count = self._df.dtypes.astype(str).value_counts().to_dict()
        numeric_df = self._df.select_dtypes(include="number")
        
        return DatasetInfo(
            rows=len(self._df),
            columns=len(self._df.columns),
            dtypes=dtypes_count,
            numeric_columns=len(numeric_df.columns),
            missing_values=int(numeric_df.isna().sum().sum()) if not numeric_df.empty else 0,
            current_section=self._current_section
        )

    def set_section(self, section: str):
        self._current_section = section

    def set_lineage(self, **kwargs):
        self._lineage.update(kwargs)

    def get_lineage(self) -> dict:
        return dict(self._lineage)

# Global instance
data_manager = DataManager()

# ======================================================================================
# Utility Functions
# ======================================================================================
_VALID_IDENT = re.compile(r"^[A-Za-z_]\w*$")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")

def _needs_quotes(name: str) -> bool:
    return not bool(_VALID_IDENT.match(name))

def auto_quote(expr: str, columns: list) -> str:
    out = expr
    for col in sorted(columns, key=len, reverse=True):
        if _needs_quotes(col):
            out = re.sub(rf"(?<!`)({re.escape(col)})(?!`)", r"`\1`", out)
    return out

def percents_to_fractions(expr: str) -> str:
    return _PERCENT.sub(lambda m: f"({m.group(1)}/100)", expr)

def inject_median(expr: str, df: pd.DataFrame) -> str:
    def sub(m):
        c = m.group(1).strip()
        if c in df.columns:
            try:
                val = pd.to_numeric(df[c], errors="coerce").median(skipna=True)
                return str(float(val))
            except Exception:
                return m.group(0)
        return m.group(0)
    return re.sub(r"\bmedian\s*\(\s*([A-Za-z_]\w*)\s*\)", sub, expr, flags=re.I)

def apply_command(df: pd.DataFrame, cmd: str):
    if df is None or df.empty:
        return df, "No data."
    
    expr = cmd.strip()
    if not expr:
        return df, "Empty command."
    
    expr = percents_to_fractions(expr)
    expr = auto_quote(expr, list(df.columns))
    expr = inject_median(expr, df)
    
    # Handle assignment (new column creation)
    if "=" in expr:
        try:
            new_col, rhs = [x.strip() for x in expr.split("=", 1)]
            out = df.copy()
            out[new_col] = out.eval(rhs)
            return out, f"Derived: {new_col}"
        except Exception as e:
            return df, f"Derive error: {e}"
    
    # Handle filtering
    try:
        mask = df.eval(expr)
        if mask.dtype != bool:
            return df, "Filter expression did not evaluate to boolean."
        return df[mask].copy(), "Filtered."
    except Exception as e:
        try:
            return df.query(expr, engine="python").copy(), "Filtered."
        except Exception as e2:
            return df, f"Filter error: {e} | {e2}"

def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()

def create_plot_base64(plot_func, *args, **kwargs) -> str:
    """Helper to create matplotlib plots and return as base64 string"""
    plt.clf()
    fig, ax = plt.subplots(figsize=(10, 6))
    plot_func(ax, *args, **kwargs)
    plt.tight_layout()
    
    buffer = BytesIO()
    plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
    buffer.seek(0)
    image_png = buffer.getvalue()
    buffer.close()
    plt.close(fig)
    
    graphic = base64.b64encode(image_png)
    return graphic.decode('utf-8')

def create_correlation_heatmap(df: pd.DataFrame) -> str:
    """Create correlation heatmap and return as base64"""
    numeric_df = df.select_dtypes(include="number")
    if numeric_df.empty:
        return ""
    
    def plot_heatmap(ax, data):
        # Get top variables by variance
        var_series = data.var().sort_values(ascending=False)
        keep_cols = var_series.index[:min(15, len(var_series))].tolist()
        corr_matrix = data[keep_cols].corr()
        
        sns.heatmap(corr_matrix, annot=True, cmap='coolwarm', center=0,
                   square=True, ax=ax, cbar_kws={"shrink": .8})
        ax.set_title('Correlation Heatmap')
    
    return create_plot_base64(plot_heatmap, numeric_df)

def create_scatter_plot(df: pd.DataFrame, x_col: str, y_col: str) -> str:
    """Create scatter plot and return as base64"""
    def plot_scatter(ax, data, x, y):
        ax.scatter(data[x], data[y], alpha=0.6)
        ax.set_xlabel(x)
        ax.set_ylabel(y)
        ax.set_title(f'{x} vs {y}')
    
    return create_plot_base64(plot_scatter, df, x_col, y_col)

def create_bar_chart(df: pd.DataFrame, label_col: str, value_col: str, n: int = 20) -> str:
    """Create bar chart and return as base64"""
    def plot_bar(ax, data, label, value, top_n):
        top_data = data[[label, value]].dropna().nlargest(top_n, value)
        ax.bar(range(len(top_data)), top_data[value])
        ax.set_xticks(range(len(top_data)))
        ax.set_xticklabels(top_data[label].astype(str), rotation=45, ha='right')
        ax.set_ylabel(value)
        ax.set_title(f'Top {top_n} by {value}')
    
    return create_plot_base64(plot_bar, df, label_col, value_col, n)

# ======================================================================================
# FastAPI Application
# ======================================================================================
app = FastAPI(title="DataCanvas Web", description="Web-based Data Analysis Tool", version="2.0.0")

# Mount static files
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# ======================================================================================
# API Endpoints
# ======================================================================================

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Main dashboard page"""
    return templates.TemplateResponse("index.html", {
        "request": request,
        "dataset_info": data_manager.get_info()
    })

@app.get("/api/dataset/info")
async def get_dataset_info():
    """Get current dataset information"""
    return data_manager.get_info()

@app.get("/api/dataset/data")
async def get_dataset_data(limit: int = 1000):
    """Get dataset rows (preview)"""
    if data_manager.df.empty:
        return {"columns": [], "data": []}
    
    preview_df = data_manager.df.head(limit)
    return {
        "columns": preview_df.columns.tolist(),
        "data": preview_df.fillna("").to_dict('records')
    }

@app.get("/api/dataset/columns")
async def get_columns():
    """Get column names and types"""
    if data_manager.df.empty:
        return {"columns": []}
    
    df = data_manager.df
    columns_info = []
    for col in df.columns:
        col_type = str(df[col].dtype)
        null_count = df[col].isnull().sum()
        columns_info.append({
            "name": col,
            "type": col_type,
            "null_count": int(null_count)
        })
    
    return {"columns": columns_info}

@app.post("/api/dataset/upload")
async def upload_csv(file: UploadFile = File(...)):
    """Upload and load a CSV file"""
    if not file.filename.lower().endswith('.csv'):
        raise HTTPException(status_code=400, detail="Only CSV files are supported")
    
    try:
        # Save uploaded file
        file_path = os.path.join("uploads", file.filename)
        with open(file_path, "wb") as buffer:
            content = await file.read()
            buffer.write(content)
        
        # Load CSV with type inference
        df = pd.read_csv(file_path, low_memory=False, dtype=str)
        
        # Smart type conversion
        for col in df.columns:
            s = df[col].astype(str).str.replace(",", "", regex=False)
            numeric = pd.to_numeric(s, errors="coerce")
            if numeric.notna().mean() > 0.7:
                df[col] = numeric
        
        data_manager.df = df
        data_manager.set_lineage(source=file.filename)
        
        return {"message": f"Successfully loaded {file.filename}", "info": data_manager.get_info()}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error loading CSV: {str(e)}")

@app.post("/api/dataset/command")
async def execute_command(request: CommandRequest):
    """Execute a data manipulation command"""
    try:
        result_df, message = apply_command(data_manager.df, request.command)
        data_manager.df = result_df
        
        return {
            "message": message,
            "info": data_manager.get_info()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Command execution error: {str(e)}")

@app.post("/api/dataset/filter/columns")
async def filter_columns(selection: ColumnSelection):
    """Apply column filtering"""
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    try:
        df = data_manager.df
        if selection.columns:
            # Validate columns exist
            missing_cols = [col for col in selection.columns if col not in df.columns]
            if missing_cols:
                raise HTTPException(status_code=400, detail=f"Columns not found: {missing_cols}")
            
            if not selection.show_only:
                # Destructive: keep only selected columns
                data_manager.df = df[selection.columns].copy()
            # For show_only, we'll return the filtered view but not modify the main dataset
        
        return {"message": "Column filter applied", "info": data_manager.get_info()}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Column filter error: {str(e)}")

@app.post("/api/dataset/filter/rows")
async def filter_rows(filter_req: RowFilter):
    """Apply row filtering"""
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    try:
        df = data_manager.df
        start = max(1, filter_req.start_row)
        end = max(start, filter_req.end_row)
        
        # Apply row range
        result_df = df.iloc[start-1:end].copy()
        
        # Apply top N if specified
        if filter_req.top_n_column and filter_req.top_n_column in result_df.columns:
            try:
                result_df = result_df.nlargest(filter_req.top_n_count, filter_req.top_n_column)
            except Exception:
                pass  # Ignore if top N fails
        
        data_manager.df = result_df
        return {"message": "Row filter applied", "info": data_manager.get_info()}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Row filter error: {str(e)}")

@app.get("/api/charts/correlation")
async def get_correlation_chart():
    """Generate correlation heatmap"""
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    try:
        chart_b64 = create_correlation_heatmap(data_manager.df)
        if not chart_b64:
            raise HTTPException(status_code=400, detail="No numeric columns for correlation")
        
        return {"chart": chart_b64, "type": "heatmap"}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Chart generation error: {str(e)}")

@app.get("/api/charts/scatter")
async def get_scatter_chart(x_col: str, y_col: str):
    """Generate scatter plot"""
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    df = data_manager.df
    if x_col not in df.columns or y_col not in df.columns:
        raise HTTPException(status_code=400, detail="Columns not found")
    
    try:
        chart_b64 = create_scatter_plot(df, x_col, y_col)
        return {"chart": chart_b64, "type": "scatter"}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Chart generation error: {str(e)}")

@app.get("/api/charts/bar")
async def get_bar_chart(label_col: str, value_col: str, top_n: int = 20):
    """Generate bar chart"""
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    df = data_manager.df
    if label_col not in df.columns or value_col not in df.columns:
        raise HTTPException(status_code=400, detail="Columns not found")
    
    try:
        chart_b64 = create_bar_chart(df, label_col, value_col, top_n)
        return {"chart": chart_b64, "type": "bar"}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Chart generation error: {str(e)}")

@app.post("/api/dataset/promote/governed")
async def promote_to_governed(request: PromoteRequest):
    """Export dataset as governed view"""
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data to export")
    
    if len(request.purpose.strip()) < 10:
        raise HTTPException(status_code=400, detail="Purpose must be at least 10 characters")
    
    try:
        # Create governed view directory
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        view_dir = os.path.join("governed_views", f"view_{ts}")
        os.makedirs(view_dir, exist_ok=True)
        
        # Save dataset
        data_path = os.path.join(view_dir, "dataset.csv")
        data_manager.df.to_csv(data_path, index=False)
        
        # Save metadata
        with open(os.path.join(view_dir, "purpose.txt"), "w", encoding="utf-8") as f:
            f.write(request.purpose.strip() + "\n\n--- Lineage ---\n")
            f.write(json.dumps(data_manager.get_lineage(), indent=2, default=str))
        
        # Generate hash
        digest = sha256_file(data_path)
        with open(os.path.join(view_dir, "hash.sha256"), "w") as f:
            f.write(digest)
        
        # Update manifest
        manifest_path = os.path.join("governed_views", "export_manifest.json")
        manifest = []
        if os.path.exists(manifest_path):
            with open(manifest_path) as f:
                manifest = json.load(f)
        
        manifest.append({
            "timestamp": ts,
            "file": data_path,
            "hash": digest,
            "purpose": request.purpose,
            "lineage": data_manager.get_lineage(),
            "format": "csv"
        })
        
        with open(manifest_path, "w") as f:
            json.dump(manifest, f, indent=2, default=str)
        
        return {"message": f"Governed view created: {view_dir}"}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Export error: {str(e)}")

@app.post("/api/archive/create")
async def create_archive():
    """Create archive of governed views"""
    if not os.path.exists("governed_views"):
        raise HTTPException(status_code=404, detail="No governed_views directory found")
    
    try:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_name = os.path.join("archives", f"DataCanvas_Archive_{ts}.zip")
        
        with zipfile.ZipFile(zip_name, "w", zipfile.ZIP_DEFLATED) as zipf:
            for root, _, files in os.walk("governed_views"):
                for file in files:
                    file_path = os.path.join(root, file)
                    arc_name = os.path.relpath(file_path, start="governed_views")
                    zipf.write(file_path, arc_name)
        
        return {"message": f"Archive created: {zip_name}"}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Archive error: {str(e)}")

@app.get("/api/dataset/snapshot")
async def save_snapshot(label: str):
    """Save current dataset as snapshot"""
    if data_manager.df.empty:
        raise HTTPException(status_code=400, detail="No data to save")
    
    try:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = os.path.join("projects", f"{label}_{ts}.csv")
        data_manager.df.to_csv(filename, index=False)
        
        return {"message": f"Snapshot saved: {filename}"}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Save error: {str(e)}")
    
# 1. FOLDER UPLOAD WITH MULTIPLE CSV UNION
@app.post("/api/dataset/upload/folder")
async def upload_folder(files: List[UploadFile] = File(...)):
    """Upload multiple CSVs and union them"""
    if not all(f.filename.lower().endswith('.csv') for f in files):
        raise HTTPException(status_code=400, detail="Only CSV files supported")
    
    frames = []
    sources = []
    
    for file in files:
        # Save and process each CSV
        df = pd.read_csv(file.file, low_memory=False, dtype=str)
        # Apply numeric conversion logic...
        frames.append(df)
        sources.append(file.filename)
    
    # Outer join concat (union columns)
    combined_df = pd.concat(frames, ignore_index=True, sort=False)
    data_manager.df = combined_df
    data_manager.set_lineage(source="; ".join(sources[:6]) + (" …" if len(sources)>6 else ""))
    
    return {"message": f"Loaded {len(files)} CSV files", "info": data_manager.get_info()}

# 2. ADVANCED ROW FILTERING
class AdvancedRowFilter(BaseModel):
    start_row: int = 1
    end_row: int = 1000
    top_n_column: Optional[str] = None
    top_n_count: int = 100
    apply_both: bool = False  # Apply row range AND top N

@app.post("/api/dataset/filter/rows/advanced")
async def advanced_row_filter(filter_req: AdvancedRowFilter):
    """Advanced row filtering with proper row range + TopN"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    # Apply row range first
    start = max(1, filter_req.start_row)
    end = max(start, filter_req.end_row)
    result_df = df.iloc[start-1:end].copy()
    
    # Then apply TopN if specified
    if filter_req.top_n_column and filter_req.top_n_column in result_df.columns:
        try:
            if filter_req.apply_both:
                # TopN on the row-filtered data
                result_df = result_df.nlargest(filter_req.top_n_count, filter_req.top_n_column)
            else:
                # TopN on original data, ignore row range
                result_df = df.nlargest(filter_req.top_n_count, filter_req.top_n_column)
        except Exception as e:
            return {"message": f"TopN failed: {e}", "data_applied": "row_range_only"}
    
    data_manager.df = result_df
    return {"message": "Advanced row filter applied", "info": data_manager.get_info()}

# 3. COLUMN PREVIEW MODE (NON-DESTRUCTIVE)
@app.post("/api/dataset/preview/columns")
async def preview_columns(selection: ColumnSelection):
    """Preview selected columns without modifying main dataset"""
    df = data_manager.df
    if df.empty or not selection.columns:
        raise HTTPException(status_code=400, detail="No data or columns selected")
    
    preview_df = df[selection.columns].head(100)
    return {
        "columns": preview_df.columns.tolist(),
        "data": preview_df.fillna("").to_dict('records'),
        "preview_mode": True,
        "total_rows": len(df)
    }

# 4. SECTION-BASED NAVIGATION
sections = {
    0: "Home", 1: "Staging", 2: "Explorer", 3: "Buckets", 
    4: "Goals", 5: "Views", 6: "Archives", 7: "Logs", 8: "Charts"
}

@app.post("/api/navigation/section/{section_id}")
async def switch_section(section_id: int):
    """Switch to different application section"""
    if section_id not in sections:
        raise HTTPException(status_code=400, detail="Invalid section")
    
    section_name = sections[section_id]
    data_manager.set_section(section_name)
    
    # Return section-specific data/config
    section_config = {
        "name": section_name,
        "available_actions": get_section_actions(section_id),
        "dataset_info": data_manager.get_info()
    }
    
    return section_config

def get_section_actions(section_id: int) -> List[str]:
    """Get available actions for each section"""
    action_map = {
        0: ["upload_csv", "basic_analysis"],
        2: ["advanced_filtering", "exploration_charts"], 
        3: ["data_bucketing", "categorization"],
        4: ["goal_setting", "target_analysis"],
        5: ["view_management", "governed_exports"],
        6: ["archive_management", "version_control"],
        7: ["audit_logs", "lineage_tracking"],
        8: ["advanced_charts", "statistical_analysis"]
    }
    return action_map.get(section_id, [])

# 5. INTERACTIVE CHARTS WITH PLOTLY (instead of static matplotlib)
@app.get("/api/charts/interactive/correlation")
async def get_interactive_correlation():
    """Generate interactive correlation chart using Plotly"""
    import plotly.graph_objects as go
    import plotly.express as px
    from plotly.utils import PlotlyJSONEncoder
    import json
    
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    numeric_df = df.select_dtypes(include="number")
    if numeric_df.empty:
        raise HTTPException(status_code=400, detail="No numeric columns")
    
    # Get top variables by variance
    var_series = numeric_df.var().sort_values(ascending=False)
    keep_cols = var_series.index[:min(15, len(var_series))].tolist()
    corr_matrix = numeric_df[keep_cols].corr()
    
    # Create Plotly heatmap
    fig = go.Figure(data=go.Heatmap(
        z=corr_matrix.values,
        x=corr_matrix.columns,
        y=corr_matrix.columns,
        colorscale='RdBu',
        zmid=0,
        text=corr_matrix.values,
        texttemplate="%{text:.2f}",
        textfont={"size": 10}
    ))
    
    fig.update_layout(
        title="Interactive Correlation Heatmap",
        xaxis_title="Variables",
        yaxis_title="Variables"
    )
    
    # Return JSON for frontend
    graphJSON = json.dumps(fig, cls=PlotlyJSONEncoder)
    return {"chart": graphJSON, "type": "plotly_heatmap"}

# 6. COMPREHENSIVE DINF (DATA INTELLIGENCE) ANALYSIS  
@app.get("/api/analysis/dinf")
async def data_intelligence_analysis():
    """Comprehensive data intelligence analysis like original DInf dialog"""
    df = data_manager.df
    if df.empty:
        raise HTTPException(status_code=400, detail="No data loaded")
    
    analysis = {
        "basic_stats": {
            "rows": len(df),
            "columns": len(df.columns),
            "memory_usage": df.memory_usage(deep=True).sum(),
            "dtypes": df.dtypes.astype(str).value_counts().to_dict()
        },
        "missing_data": df.isnull().sum().to_dict(),
        "numeric_analysis": {},
        "categorical_analysis": {},
        "correlations": {},
        "outliers": {},
        "data_quality_score": 0
    }
    
    # Numeric column analysis
    numeric_df = df.select_dtypes(include="number")
    if not numeric_df.empty:
        analysis["numeric_analysis"] = {
            "summary_stats": numeric_df.describe().to_dict(),
            "skewness": numeric_df.skew().to_dict(),
            "kurtosis": numeric_df.kurtosis().to_dict()
        }
        
        # Top correlations
        corr_matrix = numeric_df.corr()
        # Get upper triangle correlations
        corr_pairs = []
        for i in range(len(corr_matrix.columns)):
            for j in range(i+1, len(corr_matrix.columns)):
                corr_pairs.append({
                    "var1": corr_matrix.columns[i],
                    "var2": corr_matrix.columns[j], 
                    "correlation": corr_matrix.iloc[i,j]
                })
        
        # Sort by absolute correlation
        corr_pairs.sort(key=lambda x: abs(x["correlation"]), reverse=True)
        analysis["correlations"]["top_pairs"] = corr_pairs[:10]
    
    # Categorical analysis  
    categorical_df = df.select_dtypes(include=["object", "category"])
    if not categorical_df.empty:
        analysis["categorical_analysis"] = {
            "unique_counts": categorical_df.nunique().to_dict(),
            "most_frequent": {col: categorical_df[col].mode().iloc[0] if len(categorical_df[col].mode()) > 0 else None 
                            for col in categorical_df.columns}
        }
    
    # Simple data quality score (0-100)
    quality_factors = []
    quality_factors.append(min(100, (1 - df.isnull().sum().sum() / df.size) * 100))  # Completeness
    if not numeric_df.empty:
        quality_factors.append(min(100, len(numeric_df.columns) / len(df.columns) * 100))  # Numeric ratio
    
    analysis["data_quality_score"] = sum(quality_factors) / len(quality_factors) if quality_factors else 0
    
    return analysis

# 7. COMMAND AUTOCOMPLETE SUGGESTIONS
@app.get("/api/commands/suggestions")
async def get_command_suggestions(partial_command: str = ""):
    """Get command suggestions for autocomplete"""
    df = data_manager.df
    suggestions = []
    
    # Basic command templates
    base_commands = [
        "new_column = ",
        "filtered_data = column > ",
        "percentage = (column / total) * 100",
        "normalized = (column - mean) / std",
        "median(",
        "abs(",
        "round(",
        "clip("
    ]
    
    # Add column names
    if not df.empty:
        for col in df.columns:
            col_name = f"`{col}`" if _needs_quotes(col) else col
            suggestions.extend([
                f"new_{col.lower().replace(' ', '_')} = {col_name} * ",
                f"{col_name} >= ",
                f"median({col_name})",
                f"abs({col_name})"
            ])
    
    # Filter suggestions based on partial command
    if partial_command:
        suggestions = [s for s in suggestions if partial_command.lower() in s.lower()]
    
    return {"suggestions": suggestions[:20]}  # Limit to 20 suggestions

# ======================================================================================
# Run server
# ======================================================================================
if __name__ == "__main__":
    print("Starting DataCanvas FastAPI Server...")
    print("Dashboard will be available at: http://localhost:8000")
    print("API documentation at: http://localhost:8000/docs")
    
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )