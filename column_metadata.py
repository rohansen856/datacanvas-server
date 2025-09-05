#!/usr/bin/env python3
"""
Column metadata and descriptions for BigHMAI storage system metrics.
Provides human-readable descriptions for all column headers.
"""

from typing import Dict, List, Optional
import re

# Column metadata organized by table/metric type
COLUMN_METADATA = {
    # Common SMF fields across all tables
    "common_smf": {
        "SMFRSDTE": "Date (in the form of 0cyydddF) when the record was moved to the SMF buffer.",
        "SMFRSTME": "Time since midnight (in hundredths of a second) when the record was moved to the SMF buffer.",
        "SMFRSSID": "System identification",
        "SMFRSSSI": "Subsystem identification.",
        "SMFRSIDT": "Interval start date (in the same format as SMFRSDTE: 0cyydddF).",
        "SMFRSITM": "Interval start time (time since midnight, in hundredths of a second).",
        "SMFRSETM": "Time from when the record was output in the previous interval (in hundredths of a second).",
        "SMFRSINT": "Value of INTVAL used in the interval.",
        "SMFRSSYN": "Value of SYNCVAL used in the interval.",
        "SMFRSMDL": "Storage system model identifier.",
        "SMFRSMIC": "Storage system microcode version.",
        "SMFRSSN": "Storage system serial number.",
    },
    
    # CLPR (Cache Logical Partition) metrics
    "clpr": {
        "RRS3MPID": "ID of the MP blade or MP unit.",
        "RRS3CLID": "Number of the CLPR.",
        "RRS3CLNM": "Name of the CLPR.",
        "RRS3CCUR": "Usage rate of the CLPR cache (in hundredths of a percent).",
        "RRS3CWPU": "Usage rate of write-pending data in the CLPR cache (in hundredths of a percent).",
        "RRS3CFPU": "Usage rate of the data for which CFW is pending in the CLPR cache (in hundredths of a percent).",
        "RRS3CSFU": "Usage rate of the sidefile in the CLPR cache (in hundredths of a percent).",
        "RRS3CRRO": "Number of random read I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CRRH": "Number of cache hits of random read I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CRWO": "Number of random write I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CRWH": "Number of cache hits of random write I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CSRO": "Number of sequential read I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CSRH": "Number of cache hits of sequential read I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CSWO": "Number of sequential write I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CSWH": "Number of cache hits of sequential write I/O operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CFRH": "Number of cache hits of CFW read operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CFWO": "Number of CFW operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CFRO": "Number of CFW read operations using the CLPR allocated to this MPB.",
        "RRS3CFWH": "Number of cache hits of CFW operations using the CLPR allocated to this MPB or MPU.",
        "RRS3CSOD": "Number of sequential data transfers from the drive to the cache by using the CLPR allocated to this MPB or MPU.",
        "RRS3CNOD": "Number of normal data transfers from the drive to the cache by using the CLPR allocated to this MPB or MPU.",
        "RRS3CNOC": "Number of data transfers from the cache to the drive by using the CLPR allocated to this MPB or MPU.",
        "RRS3CNBD": "Amount of data (in units of 128 KB) transferred from the drive to the cache by using the CLPR allocated to this MPB or MPU.",
        "RRS3CNBC": "Amount of data (in units of 128 KB) transferred from the cache to the drive by using the CLPR allocated to this MPB or MPU.",
    },
    
    # LDEV (Logical Device) metrics
    "ldev": {
        "LDEVID": "LDEV ID (LDKC:CU:CCA)",
        "RRS2CU": "CU number",
        "RRS2CCA": "CCA number",
        "RRS2SSID": "Subsystem ID (SSID)",
        "RRS2DEVN": "Device number",
        "RRS2VSN": "Volume serial number",
        "RRS2STOR": "Storage type",
        "RRS2CYL": "Number of cylinders",
        "RRS2SCS": "Number of tracks per cylinder",
        "RRS2DVN": "Device name",
        "RRS2TYPE": "Device type",
        "RRS2CLID": "CLPR number",
        "RRS2MPID": "MP blade ID",
        "RRS2PLID": "Pool ID",
        "RRS2PGRP": "Parity group number",
        "RRS2PSUB": "Parity group sub number",
        "RRS2EMUT": "Emulation type (0x0093: 3390-3, 0x0099: 3390-9, 0x009F: 3390-L, 0x009E: 3390-M, 0x009A: 3390-A, 0x009B: 3390-V)",
        "RRS2DTOD": "Time when the record information was obtained (in total number of seconds since Jan 1, 1970).",
        "RRS2BR": "Number of random read I/O operations.",
        "RRS2BRH": "Number of cache hits of random read I/O operations",
        "RRS2BW": "Number of random write I/O operations",
        "RRS2BWH": "Number of cache hits of random write I/O operations.",
        "RRS2SR": "Number of sequential read I/O operations.",
        "RRS2SRH": "Number of cache hits of sequential read I/O operations.",
        "RRS2SW": "Number of sequential write I/O operations.",
        "RRS2SWH": "Number of cache hits of sequential write I/O operations",
        "RRS2CFR": "Number of CFW (Cache Fast Write) read I/O operations.",
        "RRS2CFRH": "Number of cache hits of CFW (Cache Fast Write) read I/O operations.",
        "RRS2CFW": "Number of CFW (Cache Fast Write) write I/O operations.",
        "RRS2CFWH": "Number of cache hits of CFW (Cache Fast Write) write I/O operations.",
        "RRS2STRK": "Number of staging tracks.",
        "RRS2OTRK": "Number of offload tracks.",
        "RRS2CTRK": "Number of cache-to-cache copy tracks.",
        "RRS2RTRD": "Read track hit rate.",
        "RRS2RTWR": "Write track hit rate.",
    },
    
    # MPB (MP Blade/Unit) metrics
    "mpb": {
        "RRS3MPID": "ID of the MP blade or MP unit.",
        "RRS3MPNM": "Name of the MP blade or MP unit.",
        "RRS3MUR": "Rate of MPB or MPU usage (in hundredths of a percent).",
        "RRS3MUOT": "Rate of MPB or MPU usage by Open Target operations (in hundredths of a percent).",
        "RRS3MUOI": "Rate of MPB or MPU usage by Open Initiator operations (in hundredths of a percent).",
        "RRS3MUOE": "Rate of MPB or MPU usage by Open External operations (in hundredths of a percent).",
        "RRS3MUMT": "Rate of MPB or MPU usage by MF Target operations (in hundredths of a percent).",
        "RRS3MUMI": "Rate of MPB or MPU usage by MF Initiator operations (in hundredths of a percent).",
        "RRS3MUBE": "Rate of MPB or MPU usage by DKA operations (in hundredths of a percent).",
        "RRS3MURO": "Rate of MPB or MPU usage by asynchronous operations other than port or DKA operations (in hundredths of a percent).",
    },
    
    # MPRank20 metrics
    "mprank20": {
        "RRS6MPB": "ID of the MP blade or MP unit.",
        "RRS6MP": "Sequence number of the MP in the MP blade or MP unit.",
        "RRS6RPTY": "Processing type.",
        "RRS6ROWN": "Resource owner name.",
        "RRS6RUR": "Rate of MPB or MPU usage by the resource (in hundredths of a percent).",
        "RRS6RID": "Resource ID.",
    },
    
    # PGRP (Parity Group) metrics
    "pgrp": {
        "RRS4PGID": "Parity group number.",
        "RRS4PGSC": "Sub number of the parity group.",
        "RRS4PSID": "Sub number of the parity group.",
        "RRS4CLID": "Number of the CLPR to which the parity group is assigned.",
        "RRS4TYPE": "Parity group type.",
        "RRS4MDEL": "Disk model.",
        "RRS4RLVL": "RAID level.",
        "RRS4PLID": "Pool ID.",
        "RRS4BEMU": "Base emulation type of the parity group.",
        "RRS4SODC": "Number of times that sequential data is transferred from a drive to the cache.",
        "RRS4RODC": "Number of times that random data is transferred from a drive to the cache.",
        "RRS4NOCD": "Number of times that data is transferred from the cache to a drive.",
        "RRS4NBDC": "Amount of data (in units of 128 KB) transferred from a drive to the cache.",
        "RRS4NBCD": "Amount of data (in units of 128 KB) transferred from the cache to a drive.",
        "RRS4NTDC": "Busy time (in milliseconds) for data transfer from a drive to the cache.",
        "RRS4NTCD": "Busy time (in milliseconds) for data transfer from the cache to a drive.",
    },
    
    # PORT metrics
    "port": {
        "RRS5POID": "Internal port ID. Port ID of the storage system.",
        "RRS5APID": "Adapter ID. Channel adapter ID of the storage system (SAID).",
        "RRS5WWN": "WWN. Internal World Wide Name of the port of the storage system.",
        "RRS5LTYP": "Attribute specified for the port (0: MF Target).",
        "RRS5LADR": "Link address.",
        "RRS5ERCS": "Number of times SSCH occurs during read I/O operations in command mode.",
        "RRS5EWCS": "Number of times SSCH occurs during write I/O operations in command mode.",
        "RRS5ERTS": "Number of times SSCH occurs during read I/O operations in transport mode.",
        "RRS5EWTS": "Number of times SSCH occurs during write I/O operations in transport mode.",
        "RRS5ERCB": "Number of bytes (in units of 128 KB) used by read I/O operations in command mode.",
        "RRS5EWCB": "Number of bytes (in units of 128 KB) used by write I/O operations in command mode.",
        "RRS5ERTB": "Number of bytes (in units of 128 KB) used by read I/O operations in transport mode.",
        "RRS5EWTB": "Number of bytes (in units of 128 KB) used by write I/O operations in transport mode.",
        "RRS5ERCT": "Response time (in units of 16 milliseconds) required for read I/O operations in command mode.",
        "RRS5EWCT": "Response time (in units of 16 milliseconds) required for write I/O operations in command mode.",
        "RRS5ERTT": "Response time (in units of 16 milliseconds) required for read I/O operations in transport mode.",
        "RRS5EWTT": "Response time (in units of 16 milliseconds) required for write I/O operations in transport mode.",
        "RRS5ERCO": "Number of CCW and TCW processes in read I/O operations.",
        "RRS5EWCO": "Number of CCW and TCW processes in write I/O operations.",
    },
}

def get_column_description(column_name: str, table_hint: Optional[str] = None) -> Optional[str]:
    """
    Get description for a column name.
    
    Args:
        column_name: The column name to look up
        table_hint: Optional hint about which table/metric type this might be from
    
    Returns:
        Description string if found, None otherwise
    """
    column_name = column_name.upper().strip()
    
    # Try exact match in common SMF fields first
    if column_name in COLUMN_METADATA["common_smf"]:
        return COLUMN_METADATA["common_smf"][column_name]
    
    # If table hint is provided, check that specific table first
    if table_hint:
        table_hint_lower = table_hint.lower()
        if table_hint_lower in COLUMN_METADATA:
            if column_name in COLUMN_METADATA[table_hint_lower]:
                return COLUMN_METADATA[table_hint_lower][column_name]
    
    # Search all tables
    for table_name, columns in COLUMN_METADATA.items():
        if table_name == "common_smf":
            continue  # Already checked
        if column_name in columns:
            return columns[column_name]
    
    return None

def get_table_columns_with_descriptions(table_hint: Optional[str] = None) -> Dict[str, str]:
    """
    Get all columns and their descriptions for a specific table type.
    
    Args:
        table_hint: Table type hint (clpr, ldev, mpb, etc.)
    
    Returns:
        Dictionary mapping column names to descriptions
    """
    if not table_hint:
        return {}
    
    table_hint_lower = table_hint.lower()
    result = {}
    
    # Include common SMF fields
    result.update(COLUMN_METADATA["common_smf"])
    
    # Add table-specific fields
    if table_hint_lower in COLUMN_METADATA:
        result.update(COLUMN_METADATA[table_hint_lower])
    
    return result

def detect_table_type(column_names: List[str]) -> Optional[str]:
    """
    Detect the table type based on column names.
    
    Args:
        column_names: List of column names from the table
    
    Returns:
        Detected table type or None
    """
    column_names_upper = [name.upper().strip() for name in column_names]
    
    # Count matches for each table type
    scores = {}
    for table_type, columns in COLUMN_METADATA.items():
        if table_type == "common_smf":
            continue
        
        score = sum(1 for col in columns.keys() if col in column_names_upper)
        if score > 0:
            scores[table_type] = score
    
    # Return the table type with the highest score
    if scores:
        return max(scores.items(), key=lambda x: x[1])[0]
    
    return None

def get_enhanced_column_info(column_names: List[str], table_hint: Optional[str] = None) -> List[Dict[str, str]]:
    """
    Get enhanced column information with descriptions.
    
    Args:
        column_names: List of column names
        table_hint: Optional table type hint
    
    Returns:
        List of dictionaries with name, type, and description
    """
    # Auto-detect table type if not provided
    if not table_hint:
        table_hint = detect_table_type(column_names)
    
    result = []
    for col_name in column_names:
        description = get_column_description(col_name, table_hint)
        
        # Categorize column types based on naming patterns
        col_type = "text"
        if any(pattern in col_name.upper() for pattern in ["ID", "NUM", "CNT", "AMT", "TIME", "RATE", "PCT"]):
            col_type = "numeric"
        elif "DATE" in col_name.upper() or "TIME" in col_name.upper():
            col_type = "datetime"
        elif col_name.upper().startswith("RRS") and any(c.isdigit() for c in col_name):
            col_type = "metric"
        
        result.append({
            "name": col_name,
            "type": col_type,
            "description": description or f"Storage system metric: {col_name}",
            "table_type": table_hint or "unknown"
        })
    
    return result

def get_metric_categories() -> Dict[str, Dict[str, List[str]]]:
    """
    Get metrics organized by categories for better understanding.
    
    Returns:
        Dictionary of categories with their metrics
    """
    return {
        "Cache Performance": {
            "Cache Usage": ["RRS3CCUR", "RRS3CWPU", "RRS3CFPU", "RRS3CSFU"],
            "Cache Hits": ["RRS3CRRH", "RRS3CRWH", "RRS3CSRH", "RRS3CSWH", "RRS3CFRH", "RRS3CFWH"],
            "I/O Operations": ["RRS3CRRO", "RRS3CRWO", "RRS3CSRO", "RRS3CSWO", "RRS3CFRO", "RRS3CFWO"],
        },
        "Device Performance": {
            "Read Operations": ["RRS2BR", "RRS2BRH", "RRS2SR", "RRS2SRH", "RRS2CFR", "RRS2CFRH"],
            "Write Operations": ["RRS2BW", "RRS2BWH", "RRS2SW", "RRS2SWH", "RRS2CFW", "RRS2CFWH"],
            "Track Operations": ["RRS2STRK", "RRS2OTRK", "RRS2CTRK"],
            "Hit Rates": ["RRS2RTRD", "RRS2RTWR"],
        },
        "System Resources": {
            "MP Usage": ["RRS3MUR", "RRS3MUOT", "RRS3MUOI", "RRS3MUOE", "RRS3MUMT", "RRS3MUMI", "RRS3MUBE"],
            "Data Transfer": ["RRS4SODC", "RRS4RODC", "RRS4NOCD", "RRS4NBDC", "RRS4NBCD"],
            "Response Times": ["RRS5ERCT", "RRS5EWCT", "RRS5ERTT", "RRS5EWTT"],
        },
        "System Identification": {
            "IDs": ["LDEVID", "RRS2CU", "RRS2SSID", "RRS3MPID", "RRS3CLID", "RRS4PGID"],
            "Names": ["RRS3CLNM", "RRS3MPNM", "RRS2VSN", "RRS2DVN"],
            "System Info": ["SMFRSSID", "SMFRSSSI", "SMFRSMDL", "SMFRSSN"],
        }
    }
