#!/usr/bin/env python3
"""
Database models and connection handling for DataCanvas MySQL integration.
"""

import os
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
import pandas as pd
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Float, Boolean, JSON
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.exc import SQLAlchemyError
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Database configuration
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "root")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "hmai")
MYSQL_PORT = os.getenv("MYSQL_PORT", "3306")

# SQLAlchemy setup
DATABASE_URL = f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}"

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=300,
    echo=False  # Set to True for SQL debugging
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ======================================================================================
# Database Models
# ======================================================================================

class Dataset(Base):
    """Model for storing dataset metadata and references to data tables."""
    __tablename__ = "datasets"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), unique=True, index=True, nullable=False)
    description = Column(Text)
    table_name = Column(String(255), nullable=False)  # Dynamic table name for actual data
    rows = Column(Integer, default=0)
    columns = Column(Integer, default=0)
    numeric_columns = Column(Integer, default=0)
    missing_values = Column(Integer, default=0)
    dtypes_info = Column(JSON)  # Store column types as JSON
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    source_type = Column(String(50), default="upload")  # upload, manual, query, etc.
    source_info = Column(JSON)  # Store source metadata
    is_active = Column(Boolean, default=True)

class GovernedView(Base):
    """Model for storing governed data views with lineage tracking."""
    __tablename__ = "governed_views"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    purpose = Column(Text, nullable=False)
    dataset_id = Column(Integer, nullable=False)  # Reference to source dataset
    table_name = Column(String(255), nullable=False)  # Table containing governed data
    hash_sha256 = Column(String(64), nullable=False)
    rows = Column(Integer, default=0)
    columns = Column(Integer, default=0)
    lineage_info = Column(JSON)  # Store lineage metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by = Column(String(255), default="system")
    is_archived = Column(Boolean, default=False)

class DataOperation(Base):
    """Model for tracking data operations and transformations."""
    __tablename__ = "data_operations"
    
    id = Column(Integer, primary_key=True, index=True)
    dataset_id = Column(Integer, nullable=False)
    operation_type = Column(String(50), nullable=False)  # filter, derive, transform, etc.
    command = Column(Text, nullable=False)
    result_message = Column(Text)
    rows_before = Column(Integer)
    rows_after = Column(Integer)
    columns_before = Column(Integer)
    columns_after = Column(Integer)
    execution_time_ms = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)
    success = Column(Boolean, default=True)
    error_message = Column(Text)

class ProjectSnapshot(Base):
    """Model for storing project snapshots."""
    __tablename__ = "project_snapshots"
    
    id = Column(Integer, primary_key=True, index=True)
    label = Column(String(255), nullable=False)
    dataset_id = Column(Integer, nullable=False)
    table_name = Column(String(255), nullable=False)
    rows = Column(Integer, default=0)
    columns = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    description = Column(Text)

# ======================================================================================
# Database Operations
# ======================================================================================

class DatabaseManager:
    """Manager class for database operations."""
    
    def __init__(self):
        self.engine = engine
        self.SessionLocal = SessionLocal
    
    def get_db(self) -> Session:
        """Get database session."""
        db = self.SessionLocal()
        try:
            yield db
        finally:
            db.close()
    
    def init_db(self):
        """Initialize database tables."""
        try:
            Base.metadata.create_all(bind=self.engine)
            return True
        except Exception as e:
            print(f"Error initializing database: {e}")
            return False
    
    def test_connection(self) -> bool:
        """Test database connection."""
        try:
            db = self.SessionLocal()
            from sqlalchemy import text
            db.execute(text("SELECT 1"))
            db.close()
            return True
        except Exception as e:
            print(f"Database connection error: {e}")
            return False
    
    def create_data_table(self, table_name: str, df: pd.DataFrame) -> bool:
        """Create a dynamic table to store DataFrame data."""
        try:
            # Use pandas to_sql method for dynamic table creation
            df.to_sql(
                table_name, 
                con=self.engine, 
                if_exists='replace', 
                index=False,
                method='multi'  # Faster for large datasets
            )
            return True
        except Exception as e:
            print(f"Error creating data table {table_name}: {e}")
            return False
    
    def load_data_table(self, table_name: str, limit: Optional[int] = None) -> pd.DataFrame:
        """Load data from a dynamic data table."""
        try:
            query = f"SELECT * FROM `{table_name}`"
            if limit:
                query += f" LIMIT {limit}"
            
            df = pd.read_sql(query, con=self.engine)
            return df
        except Exception as e:
            print(f"Error loading data table {table_name}: {e}")
            return pd.DataFrame()
    
    def delete_data_table(self, table_name: str) -> bool:
        """Delete a dynamic data table."""
        try:
            from sqlalchemy import text
            with self.engine.connect() as conn:
                conn.execute(text(f"DROP TABLE IF EXISTS `{table_name}`"))
                conn.commit()
            return True
        except Exception as e:
            print(f"Error deleting data table {table_name}: {e}")
            return False
    
    def get_table_info(self, table_name: str) -> Dict[str, Any]:
        """Get information about a data table."""
        try:
            from sqlalchemy import text
            with self.engine.connect() as conn:
                # Get row count
                result = conn.execute(text(f"SELECT COUNT(*) as count FROM `{table_name}`"))
                row_count = result.scalar()
                
                # Get column info
                result = conn.execute(text(f"DESCRIBE `{table_name}`"))
                columns = result.fetchall()
                
                return {
                    "rows": row_count,
                    "columns": len(columns),
                    "column_info": [{"name": col[0], "type": col[1]} for col in columns]
                }
        except Exception as e:
            print(f"Error getting table info for {table_name}: {e}")
            return {"rows": 0, "columns": 0, "column_info": []}
    
    def execute_query(self, query: str) -> pd.DataFrame:
        """Execute a custom SQL query and return DataFrame."""
        try:
            df = pd.read_sql(query, con=self.engine)
            return df
        except Exception as e:
            print(f"Error executing query: {e}")
            return pd.DataFrame()

# ======================================================================================
# Dataset CRUD Operations
# ======================================================================================

class DatasetCRUD:
    """CRUD operations for datasets."""
    
    def __init__(self, db_manager: DatabaseManager):
        self.db_manager = db_manager
    
    def create_dataset(
        self, 
        db: Session, 
        name: str, 
        df: pd.DataFrame, 
        description: str = "",
        source_type: str = "upload",
        source_info: Dict = None
    ) -> Optional[Dataset]:
        """Create a new dataset."""
        try:
            # Generate unique table name
            table_name = f"data_{name.lower().replace(' ', '_').replace('-', '_')}_{int(datetime.now().timestamp())}"
            
            # Create data table
            if not self.db_manager.create_data_table(table_name, df):
                return None
            
            # Analyze DataFrame
            numeric_cols = len(df.select_dtypes(include="number").columns)
            missing_values = int(df.isna().sum().sum())
            dtypes_info = df.dtypes.astype(str).to_dict()
            
            # Create dataset record
            dataset = Dataset(
                name=name,
                description=description,
                table_name=table_name,
                rows=len(df),
                columns=len(df.columns),
                numeric_columns=numeric_cols,
                missing_values=missing_values,
                dtypes_info=dtypes_info,
                source_type=source_type,
                source_info=source_info or {}
            )
            
            db.add(dataset)
            db.commit()
            db.refresh(dataset)
            
            return dataset
        except Exception as e:
            db.rollback()
            print(f"Error creating dataset: {e}")
            return None
    
    def get_dataset(self, db: Session, dataset_id: int) -> Optional[Dataset]:
        """Get dataset by ID."""
        return db.query(Dataset).filter(Dataset.id == dataset_id, Dataset.is_active == True).first()
    
    def get_dataset_by_name(self, db: Session, name: str) -> Optional[Dataset]:
        """Get dataset by name."""
        return db.query(Dataset).filter(Dataset.name == name, Dataset.is_active == True).first()
    
    def list_datasets(self, db: Session, skip: int = 0, limit: int = 100) -> List[Dataset]:
        """List all active datasets."""
        return db.query(Dataset).filter(Dataset.is_active == True).offset(skip).limit(limit).all()
    
    def update_dataset(
        self, 
        db: Session, 
        dataset_id: int, 
        df: pd.DataFrame = None, 
        description: str = None
    ) -> Optional[Dataset]:
        """Update dataset."""
        try:
            dataset = self.get_dataset(db, dataset_id)
            if not dataset:
                return None
            
            if description is not None:
                dataset.description = description
            
            if df is not None:
                # Update data table
                if not self.db_manager.create_data_table(dataset.table_name, df):
                    return None
                
                # Update metadata
                numeric_cols = len(df.select_dtypes(include="number").columns)
                missing_values = int(df.isna().sum().sum())
                dtypes_info = df.dtypes.astype(str).to_dict()
                
                dataset.rows = len(df)
                dataset.columns = len(df.columns)
                dataset.numeric_columns = numeric_cols
                dataset.missing_values = missing_values
                dataset.dtypes_info = dtypes_info
                dataset.updated_at = datetime.utcnow()
            
            db.commit()
            db.refresh(dataset)
            
            return dataset
        except Exception as e:
            db.rollback()
            print(f"Error updating dataset: {e}")
            return None
    
    def delete_dataset(self, db: Session, dataset_id: int) -> bool:
        """Soft delete dataset."""
        try:
            dataset = self.get_dataset(db, dataset_id)
            if not dataset:
                return False
            
            dataset.is_active = False
            db.commit()
            
            # Optionally delete the data table (uncomment if needed)
            # self.db_manager.delete_data_table(dataset.table_name)
            
            return True
        except Exception as e:
            db.rollback()
            print(f"Error deleting dataset: {e}")
            return False
    
    def get_dataset_data(self, db: Session, dataset_id: int, limit: Optional[int] = None) -> pd.DataFrame:
        """Get actual data from dataset."""
        dataset = self.get_dataset(db, dataset_id)
        if not dataset:
            return pd.DataFrame()
        
        return self.db_manager.load_data_table(dataset.table_name, limit)

# Global instances
db_manager = DatabaseManager()
dataset_crud = DatasetCRUD(db_manager)