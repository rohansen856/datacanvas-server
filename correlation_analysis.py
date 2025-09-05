#!/usr/bin/env python3
"""
Advanced Cross-Metric Correlation Analysis System
Analyzes relationships between all 6 storage metrics using timestamp alignment.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional, Any
from datetime import datetime, timedelta
import logging
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend for web
import matplotlib.pyplot as plt
import seaborn as sns
from scipy import stats
from scipy.stats import pearsonr, spearmanr, kendalltau
import base64
import io
import warnings
warnings.filterwarnings('ignore')
from database import source_db_manager
from column_metadata import get_column_description, detect_table_type, get_metric_categories

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# BigHMAI database data availability constants
BIGHMAI_DATA_START = datetime(2023, 10, 15)
BIGHMAI_DATA_END = datetime(2023, 11, 15)

class SpikeCorrelationAnalyzer:
    """
    Spike-based correlation analyzer for BigHMAI storage metrics.
    Detects spikes/peaks in metrics and analyzes temporal correlations between spike events.
    Focuses on event-based correlation rather than linear statistical correlation.
    """
    
    def __init__(self):
        self.metric_tables = {
            'clpr': None,  # Will be populated dynamically based on available tables
            'ldev': None,
            'mpb': None, 
            'pgrp': None,
            'port': None,
            'mprank20': None
        }
        self.aligned_data = None
        self.spike_events = {}
        self.correlation_results = {}
        self.insights = []
        self.excluded_column_patterns = [
            '_id', 'id', 'ID', 'Id',  # ID columns
            'SMFRSDTE', 'SMFRSTME', 'RRS2DTOD', 'DTOD',  # Timestamp columns
            '_datetime', 'timestamp', 'date', 'time',  # Generated timestamp columns
            'SMFRSSID', 'SMFRSSSI', 'SMFRSINT', 'SMFRSSYN'  # System identification columns
        ]
        
        # Spike detection parameters
        self.spike_threshold_multiplier = 1.5  # Spikes are 1.5x above rolling mean (more sensitive)
        self.rolling_window = 10  # 10-period rolling window for baseline (shorter for more responsiveness)
        self.coincidence_window = 5  # Consider spikes within 5 time periods as coincident
    
    def is_column_excluded(self, column_name: str) -> bool:
        """
        Check if a column should be excluded from correlation analysis.
        Excludes ID columns, timestamp columns, and system identification fields.
        """
        column_lower = column_name.lower()
        
        for pattern in self.excluded_column_patterns:
            if pattern.lower() in column_lower:
                return True
                
        # Additional exclusion patterns
        if column_name.endswith('_datetime'):
            return True
        if column_name.startswith('SMFRS') and column_name not in ['SMFRSMDL', 'SMFRSSN', 'SMFRSMIC']:
            return True
            
        return False
    
    def filter_analysis_columns(self, df: pd.DataFrame, metric_prefix: str) -> pd.DataFrame:
        """
        Filter DataFrame to include only columns suitable for correlation analysis.
        Excludes ID, timestamp, and system identification columns.
        """
        analysis_columns = []
        excluded_columns = []
        
        for col in df.columns:
            if not self.is_column_excluded(col):
                # Only include numeric columns for correlation
                if pd.api.types.is_numeric_dtype(df[col]):
                    analysis_columns.append(col)
                else:
                    excluded_columns.append(f"{col} (non-numeric)")
            else:
                excluded_columns.append(f"{col} (excluded pattern)")
        
        logger.info(f"Metric {metric_prefix} - Analysis columns: {len(analysis_columns)}")
        logger.info(f"Metric {metric_prefix} - Excluded columns: {excluded_columns}")
        
        if analysis_columns:
            return df[analysis_columns]
        else:
            logger.warning(f"No analysis columns found for {metric_prefix}")
            return pd.DataFrame()
        
    def get_available_metric_tables(self) -> Dict[str, List[str]]:
        """
        Discover available metric tables in the source database.
        Returns mapping of metric types to actual table names.
        """
        try:
            tables = source_db_manager.list_source_tables()
            metric_mapping = {
                'clpr': [],
                'ldev': [], 
                'mpb': [],
                'pgrp': [],
                'port': [],
                'mprank20': []
            }
            
            for table in tables:
                table_name = table['name'].lower()
                if 'clpr' in table_name:
                    metric_mapping['clpr'].append(table['name'])
                elif 'ldev' in table_name:
                    metric_mapping['ldev'].append(table['name'])
                elif 'mpb' in table_name and 'mprank' not in table_name:
                    metric_mapping['mpb'].append(table['name'])
                elif 'pgrp' in table_name:
                    metric_mapping['pgrp'].append(table['name'])
                elif 'port' in table_name:
                    metric_mapping['port'].append(table['name'])
                elif 'mprank' in table_name:
                    metric_mapping['mprank20'].append(table['name'])
            
            return metric_mapping
        except Exception as e:
            logger.error(f"Failed to get available metric tables: {e}")
            return {}
    
    def load_metric_data_with_timerange(
        self, 
        table_name: str, 
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: int = 20000
    ) -> pd.DataFrame:
        """
        Load metric data from a specific table. Uses TIMESTAMP column for alignment.
        """
        try:
            logger.info(f"Loading data from {table_name}")
            
            # Simple query to load data
            query = f"SELECT * FROM {table_name} LIMIT {limit}"
            logger.info(f"Executing query: {query}")
            
            df = source_db_manager.execute_source_query(query)
            
            if df is None or df.empty:
                logger.warning(f"No data returned from query for {table_name}")
                return pd.DataFrame()
            
            logger.info(f"Loaded from {table_name}: {len(df)} rows, columns: {list(df.columns)}")
            
            # Check if TIMESTAMP column exists
            if 'TIMESTAMP' not in df.columns:
                logger.error(f"TIMESTAMP column not found in {table_name}")
                logger.info(f"Available columns: {list(df.columns)}")
                return pd.DataFrame()
            
            # Show sample TIMESTAMP values
            sample_timestamps = df['TIMESTAMP'].dropna().head(5).tolist()
            logger.info(f"Sample TIMESTAMP values: {sample_timestamps}")
            
            logger.info(f"Final result for {table_name}: {len(df)} rows")
            return df
            
            # We use TIMESTAMP column directly - no conversion needed
            
            # Date filtering can be done later if needed using TIMESTAMP column
                
        except Exception as e:
            logger.error(f"Failed to load data from {table_name}: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return pd.DataFrame()
    
    def align_metrics_by_timestamp(self, metric_data: Dict[str, pd.DataFrame]) -> pd.DataFrame:
        """
        Align all metric dataframes by TIMESTAMP column for cross-correlation analysis.
        Uses intelligent sampling to prevent memory issues with large datasets.
        """
        if not metric_data:
            return pd.DataFrame()
        
        logger.info(f"Starting timestamp alignment for {len(metric_data)} metrics")
        
        # Use the TIMESTAMP column directly
        timestamp_col = 'TIMESTAMP'
        aligned_dfs = []
        
        for metric, df in metric_data.items():
            if df.empty:
                continue
                
            logger.info(f"Processing {metric}: {len(df)} rows, {len(df.columns)} columns")
            
            # Check if TIMESTAMP column exists
            if timestamp_col not in df.columns:
                logger.error(f"TIMESTAMP column not found in {metric}, columns: {list(df.columns)}")
                continue
            
            # Clean and prepare the dataframe
            df_clean = df.dropna(subset=[timestamp_col]).copy()
            logger.info(f"After cleaning NaN timestamps in {metric}: {len(df_clean)} rows")
            
            # Sample data if too large
            if len(df_clean) > 10000:
                sample_rate = max(1, len(df_clean) // 5000)
                df_clean = df_clean.iloc[::sample_rate]
                logger.info(f"Sampled {metric} data: {len(df_clean)} rows (every {sample_rate}th row)")
            
            # Convert TIMESTAMP to datetime if it's not already
            if not pd.api.types.is_datetime64_any_dtype(df_clean[timestamp_col]):
                try:
                    df_clean[timestamp_col] = pd.to_datetime(df_clean[timestamp_col])
                    logger.info(f"Converted TIMESTAMP to datetime for {metric}")
                except Exception as e:
                    logger.error(f"Failed to convert TIMESTAMP to datetime for {metric}: {e}")
                    # Try to use it as-is
                    logger.info(f"Using TIMESTAMP as-is for {metric}")
            
            # Set timestamp as index
            df_clean = df_clean.set_index(timestamp_col)
            logger.info(f"Set TIMESTAMP as index for {metric}, index sample: {df_clean.index[:3].tolist()}")
            
            # Filter analysis columns and add metric prefix
            analysis_cols = []
            for col in df_clean.columns:
                if (not self.is_column_excluded(col) and 
                    pd.api.types.is_numeric_dtype(df_clean[col]) and
                    col != timestamp_col):
                    try:
                        # Test if column supports variance calculation
                        var_test = df_clean[col].var()
                        if pd.notna(var_test) and var_test > 0:  # Must have some variation
                            analysis_cols.append(col)
                    except (TypeError, ValueError):
                        continue
            
            if analysis_cols:
                df_filtered = df_clean[analysis_cols].copy()
                df_filtered.columns = [f"{metric}_{col}" for col in df_filtered.columns]
                aligned_dfs.append(df_filtered)
                logger.info(f"Prepared {metric}: {len(df_filtered)} rows, {len(analysis_cols)} analysis columns")
                logger.info(f"Analysis columns for {metric}: {analysis_cols[:5]}...")  # Show first 5
            else:
                logger.warning(f"No analysis columns found for {metric}")
        
        if not aligned_dfs:
            logger.error("No valid dataframes for alignment")
            return pd.DataFrame()
        
        if len(aligned_dfs) == 1:
            logger.info("Only one metric dataframe, returning as-is")
            return aligned_dfs[0]
        
        # Timestamp-based alignment with inner join for common timestamps
        logger.info(f"Performing timestamp alignment using {timestamp_col}")
        
        # Start with first dataframe
        aligned_df = aligned_dfs[0]
        logger.info(f"Base dataframe: {len(aligned_df)} rows, columns: {len(aligned_df.columns)}")
        
        # Join with other dataframes using inner join for common timestamps
        for i, df in enumerate(aligned_dfs[1:], 1):
            logger.info(f"Joining dataframe {i}: {len(df)} rows, {len(df.columns)} columns")
            
            # Check for common timestamps before joining
            common_timestamps = aligned_df.index.intersection(df.index)
            logger.info(f"Common timestamps between base and df {i}: {len(common_timestamps)}")
            
            if len(common_timestamps) == 0:
                logger.warning(f"No common timestamps between base and dataframe {i}")
                # Try outer join to see what we get
                aligned_df = aligned_df.join(df, how='outer')
                logger.info(f"After outer join {i}: {len(aligned_df)} rows")
            else:
                aligned_df = aligned_df.join(df, how='inner')  # Use inner join for common timestamps
                logger.info(f"After inner join {i}: {len(aligned_df)} rows")
            
            # If result gets too large, sample it
            if len(aligned_df) > 10000:
                sample_rate = max(1, len(aligned_df) // 5000)
                aligned_df = aligned_df.iloc[::sample_rate]
                logger.info(f"Sampled aligned data after join {i}: {len(aligned_df)} rows")
        
        # Final size check and sampling if needed
        if len(aligned_df) > 20000:
            sample_rate = len(aligned_df) // 10000
            aligned_df = aligned_df.iloc[::sample_rate]
            logger.info(f"Final sampling applied: {len(aligned_df)} rows")
        
        logger.info(f"Final aligned result: {len(aligned_df)} rows, {len(aligned_df.columns)} columns")
        return aligned_df
    
    def detect_spikes_in_column(self, series: pd.Series, column_name: str) -> pd.DataFrame:
        """
        Bulletproof spike detection using simple percentile-based approach.
        Avoids all pandas boolean ambiguity issues.
        """
        try:
            # Convert to basic numpy arrays to avoid pandas boolean issues
            values = series.values
            timestamps = series.index.values
            
            # Simple validation
            if len(values) < 10:
                logger.warning(f"Not enough data for spike detection in {column_name}: {len(values)} points")
                return pd.DataFrame()
            
            # Remove NaN values
            mask = ~pd.isna(values)
            clean_values = values[mask]
            clean_timestamps = timestamps[mask]
            
            if len(clean_values) < 10:
                logger.warning(f"Not enough clean data for spike detection in {column_name}")
                return pd.DataFrame()
            
            # Simple percentile-based spike detection (no rolling windows)
            # Use 90th percentile as threshold - top 10% are considered spikes
            threshold = float(pd.Series(clean_values).quantile(0.90))
            mean_val = float(pd.Series(clean_values).mean())
            
            logger.debug(f"Spike detection for {column_name}: threshold={threshold:.2f}, mean={mean_val:.2f}")
            
            # Find spikes using simple numpy comparison (no pandas boolean issues)
            spike_locations = []
            for i, (val, ts) in enumerate(zip(clean_values, clean_timestamps)):
                if val > threshold:
                    spike_ratio = val / mean_val if mean_val > 0 else 1.0
                    spike_locations.append({
                        'timestamp': ts,
                        'column': column_name,
                        'value': float(val),
                        'baseline': mean_val,
                        'spike_ratio': spike_ratio,
                        'threshold': threshold
                    })
            
            if spike_locations:
                spike_df = pd.DataFrame(spike_locations)
                logger.info(f"Detected {len(spike_df)} spikes in {column_name}")
                return spike_df
            else:
                logger.debug(f"No spikes detected in {column_name}")
                return pd.DataFrame()
            
        except Exception as e:
            logger.error(f"Spike detection failed for {column_name}: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return pd.DataFrame()
    
    def detect_all_spikes(self, aligned_df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
        """
        Detect spikes across all columns in the aligned dataframe.
        Returns dictionary mapping column names to their spike events.
        """
        all_spikes = {}
        
        # Filter to analysis columns only
        analysis_columns = []
        for col in aligned_df.columns:
            if (not self.is_column_excluded(col) and 
                pd.api.types.is_numeric_dtype(aligned_df[col])):
                try:
                    var_val = aligned_df[col].var()
                    if var_val > 0:  # Exclude constant columns
                        analysis_columns.append(col)
                except (TypeError, ValueError):
                    continue
        
        logger.info(f"Analyzing spikes in {len(analysis_columns)} columns")
        
        for col in analysis_columns:
            spikes_df = self.detect_spikes_in_column(aligned_df[col], col)
            if not spikes_df.empty:
                all_spikes[col] = spikes_df
        
        total_spikes = sum(len(df) for df in all_spikes.values())
        logger.info(f"Total spikes detected: {total_spikes} across {len(all_spikes)} columns")
        
        return all_spikes
    
    def find_coincident_spikes(self, all_spikes: Dict[str, pd.DataFrame]) -> List[Dict[str, Any]]:
        """
        Find spikes that occur within the coincidence window across different metrics.
        """
        coincident_events = []
        
        # Get all spike events with timestamps
        all_spike_events = []
        for col, spikes_df in all_spikes.items():
            for _, spike in spikes_df.iterrows():
                all_spike_events.append({
                    'timestamp': spike['timestamp'],
                    'column': spike['column'],
                    'metric': spike['column'].split('_')[0] if '_' in spike['column'] else 'unknown',
                    'value': spike['value'],
                    'spike_ratio': spike['spike_ratio'],
                    'baseline': spike['baseline']
                })
        
        # Sort by timestamp
        all_spike_events.sort(key=lambda x: x['timestamp'])
        
        logger.info(f"Analyzing {len(all_spike_events)} spike events for coincidences")
        
        # Find coincident spikes
        for i, spike1 in enumerate(all_spike_events):
            coincident_group = [spike1]
            
            # Look for other spikes within the coincidence window
            for j, spike2 in enumerate(all_spike_events[i+1:], i+1):
                time_diff = abs((spike2['timestamp'] - spike1['timestamp']).total_seconds() / 60)  # minutes
                
                # If beyond window, break (since events are sorted by time)
                if time_diff > self.coincidence_window * 15:  # Assuming 15-minute intervals
                    break
                
                # Only include cross-metric coincidences
                if spike1['metric'] != spike2['metric']:
                    coincident_group.append(spike2)
            
            # Deduplicate by column - keep highest spike for each column
            column_best_spikes = {}
            for spike in coincident_group:
                col = spike['column']
                if col not in column_best_spikes or spike['spike_ratio'] > column_best_spikes[col]['spike_ratio']:
                    column_best_spikes[col] = spike
            
            # Convert back to list
            deduplicated_group = list(column_best_spikes.values())
            
            # If we found cross-metric coincidences
            if len(deduplicated_group) > 1 and len(set(s['metric'] for s in deduplicated_group)) > 1:
                coincident_events.append({
                    'primary_timestamp': spike1['timestamp'],
                    'time_window_minutes': self.coincidence_window * 15,
                    'spike_count': len(deduplicated_group),
                    'metrics_involved': list(set(s['metric'] for s in deduplicated_group)),
                    'spikes': deduplicated_group,
                    'max_spike_ratio': max(s['spike_ratio'] for s in deduplicated_group),
                    'primary_spike': spike1
                })
        
        # Remove duplicates and sort by significance
        unique_events = {}
        for event in coincident_events:
            key = f"{event['primary_timestamp']}_{len(event['spikes'])}"
            if key not in unique_events or event['max_spike_ratio'] > unique_events[key]['max_spike_ratio']:
                unique_events[key] = event
        
        final_events = list(unique_events.values())
        final_events.sort(key=lambda x: x['max_spike_ratio'], reverse=True)
        
        logger.info(f"Found {len(final_events)} unique coincident spike events")
        
        return final_events[:50]  # Limit to top 50 most significant events
    
    def analyze_business_patterns(self, aligned_df: pd.DataFrame, spike_events: List[Dict]) -> Dict[str, Any]:
        """
        Analyze business patterns in the spike events (weekends, time of day, etc.)
        """
        if not spike_events:
            return {}
        
        patterns = {
            'weekday_distribution': {},
            'hour_distribution': {},
            'weekend_vs_weekday': {'weekend': 0, 'weekday': 0},
            'daily_spike_counts': {},
            'peak_hours': [],
            'peak_days': []
        }
        
        # Analyze each spike event
        for event in spike_events:
            timestamp = event['primary_timestamp']
            
            # Weekday analysis
            weekday = timestamp.strftime('%A')
            patterns['weekday_distribution'][weekday] = patterns['weekday_distribution'].get(weekday, 0) + 1
            
            # Hour analysis
            hour = timestamp.hour
            patterns['hour_distribution'][hour] = patterns['hour_distribution'].get(hour, 0) + 1
            
            # Weekend vs weekday
            if timestamp.weekday() >= 5:  # Saturday=5, Sunday=6
                patterns['weekend_vs_weekday']['weekend'] += 1
            else:
                patterns['weekend_vs_weekday']['weekday'] += 1
            
            # Daily counts
            date_str = timestamp.strftime('%Y-%m-%d')
            patterns['daily_spike_counts'][date_str] = patterns['daily_spike_counts'].get(date_str, 0) + 1
        
        # Find peak hours and days
        if patterns['hour_distribution']:
            top_hours = sorted(patterns['hour_distribution'].items(), key=lambda x: x[1], reverse=True)[:3]
            patterns['peak_hours'] = [f"{hour:02d}:00" for hour, count in top_hours]
        
        if patterns['weekday_distribution']:
            top_days = sorted(patterns['weekday_distribution'].items(), key=lambda x: x[1], reverse=True)[:3]
            patterns['peak_days'] = [day for day, count in top_days]
        
        return patterns
    
    def calculate_spike_correlations(self, aligned_df: pd.DataFrame) -> Dict[str, Any]:
        """
        Main spike correlation analysis method.
        Detects spikes and analyzes temporal correlations between spike events.
        """
        if aligned_df.empty:
            return {'spike_events': {}, 'coincident_events': [], 'business_patterns': {}, 'summary': {}}
        
        logger.info(f"Starting spike correlation analysis on {len(aligned_df)} rows, {len(aligned_df.columns)} columns")
        
        try:
            # Step 1: Detect spikes in all columns
            logger.info("Step 1: Detecting spikes in all columns...")
            all_spikes = self.detect_all_spikes(aligned_df)
            
            if not all_spikes:
                logger.warning("No spikes detected in any columns")
                return {
                    'spike_events': {},
                    'coincident_events': [],
                    'business_patterns': {},
                    'summary': {'total_spikes': 0, 'columns_with_spikes': 0, 'coincident_events': 0}
                }
            
            # Step 2: Find coincident spikes across metrics
            logger.info("Step 2: Finding coincident spikes across metrics...")
            coincident_events = self.find_coincident_spikes(all_spikes)
            
            # Step 3: Analyze business patterns
            logger.info("Step 3: Analyzing business patterns...")
            business_patterns = self.analyze_business_patterns(aligned_df, coincident_events)
            
            # Step 4: Create summary statistics
            total_spikes = sum(len(df) for df in all_spikes.values())
            columns_with_spikes = len(all_spikes)
            metrics_with_spikes = len(set(col.split('_')[0] for col in all_spikes.keys()))
            
            summary = {
                'total_spikes': total_spikes,
                'columns_with_spikes': columns_with_spikes,
                'metrics_with_spikes': metrics_with_spikes,
                'coincident_events': len(coincident_events),
                'analysis_method': 'spike_detection',
                'spike_threshold_multiplier': self.spike_threshold_multiplier,
                'rolling_window': self.rolling_window,
                'coincidence_window_periods': self.coincidence_window
            }
            
            logger.info(f"Spike analysis complete: {total_spikes} total spikes, {len(coincident_events)} coincident events")
            
            return {
                'spike_events': all_spikes,
                'coincident_events': coincident_events,
                'business_patterns': business_patterns,
                'summary': summary,
                'method_comparison': {'spike_detection': {'events': len(coincident_events), 'total_spikes': total_spikes}},
                'analysis_summary': summary
            }
            
        except Exception as e:
            logger.error(f"Failed to calculate spike correlations: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return {'spike_events': {}, 'coincident_events': [], 'business_patterns': {}, 'summary': {}}
    
    def _calculate_spearman_correlations_subset(self, df: pd.DataFrame, column_pairs: List[Tuple[str, str]]) -> List[Dict]:
        """Calculate Spearman correlations for a specific subset of column pairs."""
        correlations = []
        
        logger.info(f"Calculating Spearman correlations for {len(column_pairs)} selected pairs")
        
        for i, (col1, col2) in enumerate(column_pairs):
            if i % 10 == 0:
                logger.info(f"Spearman progress: {i}/{len(column_pairs)} pairs")
                
            metric1 = col1.split('_')[0] if '_' in col1 else 'unknown'
            metric2 = col2.split('_')[0] if '_' in col2 else 'unknown'
            
            if metric1 != metric2 and col1 in df.columns and col2 in df.columns:
                try:
                    valid_data = df[[col1, col2]].dropna()
                    if len(valid_data) > 10:
                        corr_coef, p_value = spearmanr(valid_data[col1], valid_data[col2])
                        
                        if abs(corr_coef) >= 0.1:
                            correlations.append({
                                'metric1': metric1,
                                'column1': col1,
                                'metric2': metric2,
                                'column2': col2,
                                'correlation': corr_coef,
                                'p_value': p_value,
                                'significant': p_value < 0.05,
                                'strength': self._correlation_strength(abs(corr_coef)),
                                'direction': 'positive' if corr_coef > 0 else 'negative',
                                'sample_size': len(valid_data)
                            })
                except Exception as e:
                    logger.warning(f"Failed Spearman correlation for {col1} vs {col2}: {e}")
        
        logger.info(f"Spearman correlations complete: found {len(correlations)} significant correlations")
        return correlations
    
    def _calculate_pearson_correlations(self, df: pd.DataFrame) -> List[Dict]:
        """Calculate Pearson correlations with significance testing - optimized version."""
        correlations = []
        columns = df.columns.tolist()
        
        logger.info(f"Calculating Pearson correlations for {len(columns)} columns")
        
        # Group columns by metric for faster filtering
        metric_columns = {}
        for col in columns:
            metric = col.split('_')[0] if '_' in col else 'unknown'
            if metric not in metric_columns:
                metric_columns[metric] = []
            metric_columns[metric].append(col)
        
        total_pairs = 0
        processed_pairs = 0
        
        # Calculate total number of cross-metric pairs
        for metric1, cols1 in metric_columns.items():
            for metric2, cols2 in metric_columns.items():
                if metric1 < metric2:  # Avoid duplicates
                    total_pairs += len(cols1) * len(cols2)
        
        logger.info(f"Processing {total_pairs} cross-metric correlation pairs")
        
        # Process cross-metric pairs only
        for metric1, cols1 in metric_columns.items():
            for metric2, cols2 in metric_columns.items():
                if metric1 < metric2:  # Only process each pair once
                    for col1 in cols1:
                        for col2 in cols2:
                            processed_pairs += 1
                            
                            # Log progress every 100 pairs
                            if processed_pairs % 100 == 0:
                                logger.info(f"Pearson progress: {processed_pairs}/{total_pairs} pairs ({processed_pairs/total_pairs*100:.1f}%)")
                            
                            try:
                                # Remove NaN values for correlation calculation
                                valid_data = df[[col1, col2]].dropna()
                                if len(valid_data) > 10:  # Minimum data points for meaningful correlation
                                    corr_coef, p_value = pearsonr(valid_data[col1], valid_data[col2])
                                    
                                    if abs(corr_coef) >= 0.1:  # Filter weak correlations
                                        correlations.append({
                                            'metric1': metric1,
                                            'column1': col1,
                                            'metric2': metric2,
                                            'column2': col2,
                                            'correlation': corr_coef,
                                            'p_value': p_value,
                                            'significant': p_value < 0.05,
                                            'strength': self._correlation_strength(abs(corr_coef)),
                                            'direction': 'positive' if corr_coef > 0 else 'negative',
                                            'sample_size': len(valid_data)
                                        })
                            except Exception as e:
                                logger.warning(f"Failed Pearson correlation for {col1} vs {col2}: {e}")
        
        logger.info(f"Pearson correlations complete: found {len(correlations)} significant correlations")
        return correlations
    
    def _calculate_spearman_correlations(self, df: pd.DataFrame) -> List[Dict]:
        """Calculate Spearman rank correlations (non-parametric)."""
        correlations = []
        columns = df.columns.tolist()
        
        for i, col1 in enumerate(columns):
            for col2 in columns[i+1:]:
                metric1 = col1.split('_')[0] if '_' in col1 else 'unknown'
                metric2 = col2.split('_')[0] if '_' in col2 else 'unknown'
                
                if metric1 != metric2:
                    try:
                        valid_data = df[[col1, col2]].dropna()
                        if len(valid_data) > 10:
                            corr_coef, p_value = spearmanr(valid_data[col1], valid_data[col2])
                            
                            if abs(corr_coef) >= 0.1:
                                correlations.append({
                                    'metric1': metric1,
                                    'column1': col1,
                                    'metric2': metric2,
                                    'column2': col2,
                                    'correlation': corr_coef,
                                    'p_value': p_value,
                                    'significant': p_value < 0.05,
                                    'strength': self._correlation_strength(abs(corr_coef)),
                                    'direction': 'positive' if corr_coef > 0 else 'negative',
                                    'sample_size': len(valid_data)
                                })
                    except Exception as e:
                        logger.warning(f"Failed Spearman correlation for {col1} vs {col2}: {e}")
        
        return correlations
    
    def _calculate_kendall_correlations(self, df: pd.DataFrame) -> List[Dict]:
        """Calculate Kendall's tau correlations (robust to outliers)."""
        correlations = []
        columns = df.columns.tolist()
        
        for i, col1 in enumerate(columns):
            for col2 in columns[i+1:]:
                metric1 = col1.split('_')[0] if '_' in col1 else 'unknown'
                metric2 = col2.split('_')[0] if '_' in col2 else 'unknown'
                
                if metric1 != metric2:
                    try:
                        valid_data = df[[col1, col2]].dropna()
                        if len(valid_data) > 10:
                            corr_coef, p_value = kendalltau(valid_data[col1], valid_data[col2])
                            
                            if abs(corr_coef) >= 0.1:
                                correlations.append({
                                    'metric1': metric1,
                                    'column1': col1,
                                    'metric2': metric2,
                                    'column2': col2,
                                    'correlation': corr_coef,
                                    'p_value': p_value,
                                    'significant': p_value < 0.05,
                                    'strength': self._correlation_strength(abs(corr_coef)),
                                    'direction': 'positive' if corr_coef > 0 else 'negative',
                                    'sample_size': len(valid_data)
                                })
                    except Exception as e:
                        logger.warning(f"Failed Kendall correlation for {col1} vs {col2}: {e}")
        
        return correlations
    
    def _calculate_lag_correlations(self, df: pd.DataFrame, max_lag: int = 5) -> Dict[str, Any]:
        """
        Calculate lag correlations to find time-delayed relationships.
        Useful for identifying lead-lag relationships in time series data.
        """
        lag_results = []
        columns = df.columns.tolist()
        
        # Sort dataframe by index (assuming it's time-based)
        df_sorted = df.sort_index()
        
        for col1 in columns:
            for col2 in columns:
                if col1 != col2:
                    metric1 = col1.split('_')[0] if '_' in col1 else 'unknown'
                    metric2 = col2.split('_')[0] if '_' in col2 else 'unknown'
                    
                    if metric1 != metric2:
                        try:
                            # Calculate correlations at different lags
                            lag_correlations = []
                            
                            for lag in range(-max_lag, max_lag + 1):
                                if lag == 0:
                                    # Zero lag - standard correlation
                                    valid_data = df_sorted[[col1, col2]].dropna()
                                    if len(valid_data) > 10:
                                        corr, _ = pearsonr(valid_data[col1], valid_data[col2])
                                        lag_correlations.append({'lag': lag, 'correlation': corr})
                                elif lag > 0:
                                    # Positive lag: col1 leads col2
                                    shifted_df = df_sorted.copy()
                                    shifted_df[col2] = shifted_df[col2].shift(lag)
                                    valid_data = shifted_df[[col1, col2]].dropna()
                                    if len(valid_data) > 10:
                                        corr, _ = pearsonr(valid_data[col1], valid_data[col2])
                                        lag_correlations.append({'lag': lag, 'correlation': corr})
                                else:
                                    # Negative lag: col2 leads col1
                                    shifted_df = df_sorted.copy()
                                    shifted_df[col1] = shifted_df[col1].shift(-lag)
                                    valid_data = shifted_df[[col1, col2]].dropna()
                                    if len(valid_data) > 10:
                                        corr, _ = pearsonr(valid_data[col1], valid_data[col2])
                                        lag_correlations.append({'lag': lag, 'correlation': corr})
                            
                            # Find the lag with maximum absolute correlation
                            if lag_correlations:
                                max_corr_lag = max(lag_correlations, key=lambda x: abs(x['correlation']))
                                
                                if abs(max_corr_lag['correlation']) >= 0.2:  # Higher threshold for lag correlations
                                    lag_results.append({
                                        'metric1': metric1,
                                        'column1': col1,
                                        'metric2': metric2,
                                        'column2': col2,
                                        'best_lag': max_corr_lag['lag'],
                                        'max_correlation': max_corr_lag['correlation'],
                                        'all_lags': lag_correlations,
                                        'interpretation': self._interpret_lag_correlation(max_corr_lag['lag'], metric1, metric2)
                                    })
                        
                        except Exception as e:
                            logger.warning(f"Failed lag correlation for {col1} vs {col2}: {e}")
        
        return {
            'lag_correlations': lag_results,
            'summary': {
                'pairs_analyzed': len(lag_results),
                'max_lag_tested': max_lag
            }
        }
    
    def _interpret_lag_correlation(self, lag: int, metric1: str, metric2: str) -> str:
        """Interpret the meaning of lag correlations."""
        if lag == 0:
            return f"{metric1.upper()} and {metric2.upper()} change simultaneously"
        elif lag > 0:
            return f"{metric1.upper()} changes lead {metric2.upper()} changes by {lag} time periods"
        else:
            return f"{metric2.upper()} changes lead {metric1.upper()} changes by {abs(lag)} time periods"
    
    def _correlation_strength(self, abs_corr: float) -> str:
        """Classify correlation strength."""
        if abs_corr >= 0.8:
            return 'very strong'
        elif abs_corr >= 0.6:
            return 'strong'
        elif abs_corr >= 0.4:
            return 'moderate'
        elif abs_corr >= 0.2:
            return 'weak'
        else:
            return 'very weak'
    
    def create_correlation_visualizations(self, correlation_results: Dict[str, Any], aligned_df: pd.DataFrame) -> Dict[str, str]:
        """
        Create comprehensive visualizations for correlation analysis results.
        Returns dictionary of base64-encoded images.
        """
        visualizations = {}
        
        try:
            # 1. Correlation Heatmap
            heatmap_img = self._create_correlation_heatmap(aligned_df)
            if heatmap_img:
                visualizations['correlation_heatmap'] = heatmap_img
            
            # 2. Method Comparison Chart
            if correlation_results.get('correlations'):
                method_comparison_img = self._create_method_comparison_chart(correlation_results['correlations'])
                if method_comparison_img:
                    visualizations['method_comparison'] = method_comparison_img
            
            # 3. Scatter Plot Matrix for strongest correlations
            scatter_matrix_img = self._create_scatter_matrix(aligned_df, correlation_results.get('correlations', []))
            if scatter_matrix_img:
                visualizations['scatter_matrix'] = scatter_matrix_img
            
            # 4. Time Series Plot for lag analysis
            if correlation_results.get('method_comparison', {}).get('lag_analysis'):
                lag_plot_img = self._create_lag_analysis_plot(correlation_results['method_comparison']['lag_analysis'])
                if lag_plot_img:
                    visualizations['lag_analysis'] = lag_plot_img
            
            # 5. Statistical Summary Chart
            summary_chart_img = self._create_statistical_summary_chart(correlation_results)
            if summary_chart_img:
                visualizations['statistical_summary'] = summary_chart_img
            
            logger.info(f"Created {len(visualizations)} visualizations")
            return visualizations
            
        except Exception as e:
            logger.error(f"Failed to create visualizations: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return {}
    
    def _create_correlation_heatmap(self, df: pd.DataFrame) -> Optional[str]:
        """Create a correlation heatmap showing all cross-metric correlations."""
        try:
            # Filter columns for analysis
            analysis_df = pd.DataFrame()
            for col in df.columns:
                if not self.is_column_excluded(col) and pd.api.types.is_numeric_dtype(df[col]):
                    try:
                        _ = df[col].var()
                        analysis_df[col] = df[col]
                    except (TypeError, ValueError):
                        continue
            
            if analysis_df.empty or len(analysis_df.columns) < 2:
                return None
            
            # Calculate correlation matrix
            corr_matrix = analysis_df.corr()
            
            # Create the heatmap
            plt.figure(figsize=(12, 10))
            mask = np.triu(np.ones_like(corr_matrix, dtype=bool))  # Mask upper triangle
            
            sns.heatmap(corr_matrix, 
                       mask=mask,
                       annot=True, 
                       fmt='.2f',
                       cmap='RdBu_r',
                       center=0,
                       square=True,
                       linewidths=0.5,
                       cbar_kws={"shrink": .5})
            
            plt.title('Cross-Metric Correlation Heatmap\n(Excluding ID and Timestamp Columns)', 
                     fontsize=14, fontweight='bold', pad=20)
            plt.xticks(rotation=45, ha='right')
            plt.yticks(rotation=0)
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create correlation heatmap: {e}")
            plt.close()
            return None
    
    def _create_method_comparison_chart(self, correlations: List[Dict]) -> Optional[str]:
        """Create a chart comparing different correlation methods."""
        try:
            if not correlations:
                return None
            
            # Prepare data for comparison
            df_corr = pd.DataFrame(correlations)
            
            # Group by method and calculate statistics
            method_stats = df_corr.groupby('method').agg({
                'correlation': ['count', 'mean', 'std'],
                'significant': 'sum'
            }).round(3)
            
            method_stats.columns = ['Count', 'Mean_Corr', 'Std_Corr', 'Significant_Count']
            method_stats = method_stats.reset_index()
            
            # Create subplots
            fig, ((ax1, ax2), (ax3, ax4)) = plt.subplots(2, 2, figsize=(15, 12))
            
            # 1. Method comparison - correlation counts
            ax1.bar(method_stats['method'], method_stats['Count'], color=['#2E8B57', '#4682B4', '#D2691E'])
            ax1.set_title('Number of Significant Correlations by Method', fontweight='bold')
            ax1.set_ylabel('Count')
            
            # 2. Method comparison - mean correlation strength
            ax2.bar(method_stats['method'], method_stats['Mean_Corr'], color=['#2E8B57', '#4682B4', '#D2691E'])
            ax2.set_title('Mean Correlation Strength by Method', fontweight='bold')
            ax2.set_ylabel('Mean Correlation')
            ax2.axhline(y=0, color='black', linestyle='-', alpha=0.3)
            
            # 3. Statistical significance
            ax3.bar(method_stats['method'], method_stats['Significant_Count'], color=['#2E8B57', '#4682B4', '#D2691E'])
            ax3.set_title('Statistically Significant Correlations (p < 0.05)', fontweight='bold')
            ax3.set_ylabel('Significant Count')
            
            # 4. Distribution of correlation strengths
            for method in df_corr['method'].unique():
                method_data = df_corr[df_corr['method'] == method]['correlation']
                ax4.hist(method_data, alpha=0.6, label=method.title(), bins=15)
            
            ax4.set_title('Distribution of Correlation Values by Method', fontweight='bold')
            ax4.set_xlabel('Correlation Value')
            ax4.set_ylabel('Frequency')
            ax4.legend()
            ax4.axvline(x=0, color='black', linestyle='--', alpha=0.5)
            
            plt.suptitle('Statistical Method Comparison Analysis', fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create method comparison chart: {e}")
            plt.close()
            return None
    
    def _create_scatter_matrix(self, df: pd.DataFrame, correlations: List[Dict]) -> Optional[str]:
        """Create scatter plots for the strongest correlations."""
        try:
            if not correlations:
                return None
            
            # Find the top 6 strongest correlations
            top_correlations = sorted(correlations, key=lambda x: abs(x['correlation']), reverse=True)[:6]
            
            if len(top_correlations) < 2:
                return None
            
            # Create subplots
            n_plots = min(6, len(top_correlations))
            cols = 3
            rows = (n_plots + cols - 1) // cols
            
            fig, axes = plt.subplots(rows, cols, figsize=(15, 5*rows))
            if rows == 1:
                axes = axes.reshape(1, -1)
            
            for i, corr in enumerate(top_correlations):
                if i >= n_plots:
                    break
                    
                row = i // cols
                col = i % cols
                ax = axes[row, col]
                
                col1 = corr['column1']
                col2 = corr['column2']
                
                if col1 in df.columns and col2 in df.columns:
                    # Get clean data
                    plot_data = df[[col1, col2]].dropna()
                    
                    if len(plot_data) > 0:
                        ax.scatter(plot_data[col1], plot_data[col2], alpha=0.6, s=20)
                        
                        # Add trend line
                        z = np.polyfit(plot_data[col1], plot_data[col2], 1)
                        p = np.poly1d(z)
                        ax.plot(plot_data[col1].sort_values(), p(plot_data[col1].sort_values()), 
                               "r--", alpha=0.8, linewidth=1)
                        
                        ax.set_xlabel(col1.replace('_', ' ').title())
                        ax.set_ylabel(col2.replace('_', ' ').title())
                        ax.set_title(f'{corr["method"].title()}: {corr["correlation"]:.3f}\n'
                                   f'{corr["metric1"].upper()} vs {corr["metric2"].upper()}', 
                                   fontsize=10)
                        ax.grid(True, alpha=0.3)
            
            # Hide empty subplots
            for i in range(n_plots, rows * cols):
                row = i // cols
                col = i % cols
                axes[row, col].set_visible(False)
            
            plt.suptitle('Scatter Plots of Strongest Cross-Metric Correlations', 
                        fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create scatter matrix: {e}")
            plt.close()
            return None
    
    def _create_lag_analysis_plot(self, lag_analysis: Dict[str, Any]) -> Optional[str]:
        """Create visualization for lag correlation analysis."""
        try:
            lag_correlations = lag_analysis.get('lag_correlations', [])
            if not lag_correlations:
                return None
            
            # Select top 4 lag correlations for visualization
            top_lags = sorted(lag_correlations, key=lambda x: abs(x['max_correlation']), reverse=True)[:4]
            
            fig, axes = plt.subplots(2, 2, figsize=(15, 10))
            axes = axes.flatten()
            
            for i, lag_data in enumerate(top_lags):
                if i >= 4:
                    break
                    
                ax = axes[i]
                all_lags = lag_data['all_lags']
                
                lags = [item['lag'] for item in all_lags]
                correlations = [item['correlation'] for item in all_lags]
                
                ax.plot(lags, correlations, 'o-', linewidth=2, markersize=6)
                ax.axhline(y=0, color='black', linestyle='--', alpha=0.5)
                ax.axvline(x=0, color='black', linestyle='--', alpha=0.5)
                
                # Highlight the maximum correlation
                best_lag = lag_data['best_lag']
                best_corr = lag_data['max_correlation']
                ax.scatter([best_lag], [best_corr], color='red', s=100, zorder=5)
                
                ax.set_xlabel('Lag (time periods)')
                ax.set_ylabel('Correlation')
                ax.set_title(f'{lag_data["metric1"].upper()} vs {lag_data["metric2"].upper()}\n'
                           f'Best: Lag {best_lag}, r={best_corr:.3f}', fontsize=10)
                ax.grid(True, alpha=0.3)
                
                # Add interpretation text
                interpretation = lag_data['interpretation']
                ax.text(0.02, 0.98, interpretation, transform=ax.transAxes, 
                       bbox=dict(boxstyle="round,pad=0.3", facecolor="yellow", alpha=0.7),
                       fontsize=8, verticalalignment='top', wrap=True)
            
            # Hide empty subplots
            for i in range(len(top_lags), 4):
                axes[i].set_visible(False)
            
            plt.suptitle('Lag Correlation Analysis - Time-Delayed Relationships', 
                        fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create lag analysis plot: {e}")
            plt.close()
            return None
    
    def _create_statistical_summary_chart(self, correlation_results: Dict[str, Any]) -> Optional[str]:
        """Create a comprehensive statistical summary chart."""
        try:
            correlations = correlation_results.get('correlations', [])
            analysis_summary = correlation_results.get('analysis_summary', {})
            
            if not correlations:
                return None
            
            df_corr = pd.DataFrame(correlations)
            
            fig, ((ax1, ax2), (ax3, ax4)) = plt.subplots(2, 2, figsize=(15, 12))
            
            # 1. Correlation strength distribution
            strength_counts = df_corr['strength'].value_counts()
            colors = ['#FF6B6B', '#4ECDC4', '#45B7D1', '#FFA07A', '#98D8C8']
            ax1.pie(strength_counts.values, labels=strength_counts.index, autopct='%1.1f%%', 
                   colors=colors[:len(strength_counts)])
            ax1.set_title('Distribution of Correlation Strengths', fontweight='bold')
            
            # 2. Significance by method
            sig_data = df_corr.groupby(['method', 'significant']).size().unstack(fill_value=0)
            sig_data.plot(kind='bar', ax=ax2, color=['#FF6B6B', '#45B7D1'])
            ax2.set_title('Statistical Significance by Method', fontweight='bold')
            ax2.set_xlabel('Method')
            ax2.set_ylabel('Count')
            ax2.legend(['Not Significant', 'Significant (p < 0.05)'])
            ax2.tick_params(axis='x', rotation=45)
            
            # 3. Correlation value distribution
            ax3.hist(df_corr['correlation'], bins=20, alpha=0.7, color='#4ECDC4', edgecolor='black')
            ax3.axvline(df_corr['correlation'].mean(), color='red', linestyle='--', 
                       label=f'Mean: {df_corr["correlation"].mean():.3f}')
            ax3.axvline(0, color='black', linestyle='-', alpha=0.5)
            ax3.set_xlabel('Correlation Value')
            ax3.set_ylabel('Frequency')
            ax3.set_title('Distribution of Correlation Values', fontweight='bold')
            ax3.legend()
            ax3.grid(True, alpha=0.3)
            
            # 4. Analysis summary statistics
            summary_text = f"""
Analysis Summary:
• Total Correlations: {analysis_summary.get('total_correlations', 0)}
• Columns Analyzed: {analysis_summary.get('columns_analyzed', 0)}
• Data Points: {analysis_summary.get('data_points', 0):,}
• Methods Used: {', '.join(analysis_summary.get('methods_used', []))}
• Mean |Correlation|: {df_corr['correlation'].abs().mean():.3f}
• Strongest Correlation: {df_corr['correlation'].abs().max():.3f}
• Significant Results: {df_corr['significant'].sum()} ({df_corr['significant'].mean()*100:.1f}%)
            """
            
            ax4.text(0.1, 0.9, summary_text, transform=ax4.transAxes, fontsize=11,
                    verticalalignment='top', bbox=dict(boxstyle="round,pad=0.5", 
                    facecolor="lightblue", alpha=0.8))
            ax4.set_xlim(0, 1)
            ax4.set_ylim(0, 1)
            ax4.axis('off')
            
            plt.suptitle('Advanced Correlation Analysis - Statistical Summary', 
                        fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create statistical summary chart: {e}")
            plt.close()
            return None
    
    def generate_correlation_insights(self, cross_correlations: pd.DataFrame) -> List[Dict[str, Any]]:
        """
        Generate human-readable insights from cross-correlation analysis.
        """
        insights = []
        
        if cross_correlations.empty:
            return [{"type": "warning", "text": "No significant cross-metric correlations found."}]
        
        # Top correlations
        top_correlations = cross_correlations.head(10)
        
        for _, row in top_correlations.iterrows():
            # Get column descriptions
            col1_clean = row['column1'].replace(f"{row['metric1']}_", "")
            col2_clean = row['column2'].replace(f"{row['metric2']}_", "")
            
            desc1 = get_column_description(col1_clean, row['metric1'])
            desc2 = get_column_description(col2_clean, row['metric2'])
            
            # Generate insight text
            strength = row['strength']
            direction = row['direction']
            corr_val = row['correlation']
            
            insight_text = f"**{strength.title()} {direction} correlation** ({corr_val:.3f}) detected between:\n"
            insight_text += f"• **{row['metric1'].upper()} - {col1_clean}**: {desc1 or 'Storage metric'}\n"
            insight_text += f"• **{row['metric2'].upper()} - {col2_clean}**: {desc2 or 'Storage metric'}\n"
            
            # Add interpretation
            if direction == 'positive':
                interpretation = f"When {col1_clean} in {row['metric1'].upper()} increases, {col2_clean} in {row['metric2'].upper()} also tends to increase."
            else:
                interpretation = f"When {col1_clean} in {row['metric1'].upper()} increases, {col2_clean} in {row['metric2'].upper()} tends to decrease."
            
            insight_text += f"\n**Interpretation**: {interpretation}"
            
            insights.append({
                "type": "correlation",
                "strength": strength,
                "direction": direction,
                "correlation": corr_val,
                "metric1": row['metric1'],
                "column1": col1_clean,
                "metric2": row['metric2'],
                "column2": col2_clean,
                "text": insight_text,
                "description1": desc1,
                "description2": desc2
            })
        
        # Summary insights
        if len(insights) > 0:
            strongest = insights[0]
            summary_text = f"The strongest relationship found is a **{strongest['strength']} {strongest['direction']} correlation** "
            summary_text += f"between {strongest['column1']} ({strongest['metric1'].upper()}) and {strongest['column2']} ({strongest['metric2'].upper()}). "
            summary_text += f"This suggests that these two storage components are closely interconnected in their performance behavior."
            
            insights.insert(0, {
                "type": "summary",
                "text": summary_text
            })
        
        return insights
    
    def run_spike_cross_metric_analysis(
        self,
        selected_metrics: List[str],
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit_per_metric: int = 20000
    ) -> Dict[str, Any]:
        """
        Run complete spike-based cross-metric correlation analysis.
        Focuses on detecting spikes and finding temporal coincidences across metrics.
        """
        try:
            logger.info(f"Starting spike correlation analysis for metrics: {selected_metrics}")
            
            # Get available tables
            available_tables = self.get_available_metric_tables()
            
            # Load data for selected metrics
            metric_data = {}
            for metric in selected_metrics:
                if metric in available_tables and available_tables[metric]:
                    # Use first available table for each metric type
                    table_name = available_tables[metric][0]
                    df = self.load_metric_data_with_timerange(
                        table_name, start_date, end_date, limit_per_metric
                    )
                    if not df.empty:
                        metric_data[metric] = df
            
            if not metric_data:
                return {
                    "success": False,
                    "error": "No data loaded for selected metrics"
                }
            
            # Handle single vs multiple metrics
            analysis_type = "single_metric" if len(metric_data) == 1 else "cross_metric"
            
            if len(metric_data) == 1:
                # Single metric internal analysis
                metric_name = list(metric_data.keys())[0]
                single_metric_data = list(metric_data.values())[0]
                
                # For single metric, analyze internal column relationships
                aligned_data = self.prepare_single_metric_analysis(single_metric_data, metric_name)
                
                if aligned_data.empty:
                    return {
                        "success": False,
                        "error": "Insufficient data for single metric internal analysis"
                    }
                
                logger.info(f"Single metric '{metric_name}' analysis data shape: {aligned_data.shape}")
                
                # Run internal spike analysis with different approach
                spike_results = self.calculate_single_metric_spike_correlations(aligned_data, metric_name)
                
            else:
                # Cross-metric analysis (original behavior)
                # Align data by timestamp
                aligned_data = self.align_metrics_by_timestamp(metric_data)
                
                if aligned_data.empty:
                    return {
                        "success": False, 
                        "error": "Failed to align metric data by timestamp"
                    }
                
                logger.info(f"Cross-metric aligned data shape: {aligned_data.shape}")
                
                # Perform spike correlation analysis
                spike_results = self.calculate_spike_correlations(aligned_data)
            
            # Generate spike-based insights with analysis type
            insights = self.generate_spike_insights(spike_results, selected_metrics, analysis_type)
            
            # Create spike visualizations
            visualizations = self.create_spike_visualizations(spike_results, aligned_data)
            
            # Prepare response
            return {
                "success": True,
                "metrics_loaded": list(metric_data.keys()),
                "data_points": len(aligned_data),
                "total_spikes": spike_results.get('summary', {}).get('total_spikes', 0),
                "coincident_events": len(spike_results.get('coincident_events', [])),
                "spike_results": spike_results,
                "insights": insights,
                "visualizations": visualizations,
                "available_tables": available_tables,
                "analysis_summary": {
                    **spike_results.get('analysis_summary', {}),
                    "date_range": f"{start_date.strftime('%Y-%m-%d') if start_date else 'N/A'} to {end_date.strftime('%Y-%m-%d') if end_date else 'N/A'}",
                    "visualizations_created": len(visualizations),
                    "analysis_type": "spike_detection"
                }
            }
            
        except Exception as e:
            logger.error(f"Spike cross-metric analysis failed: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return {
                "success": False,
                "error": str(e)
            }

    def generate_enhanced_insights(self, correlation_results: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Generate enhanced insights from advanced correlation analysis.
        """
        insights = []
        correlations = correlation_results.get('correlations', [])
        method_comparison = correlation_results.get('method_comparison', {})
        
        if not correlations:
            return [{"type": "warning", "text": "No significant cross-metric correlations found in the selected data range."}]
        
        try:
            # Summary insight
            total_correlations = len(correlations)
            significant_correlations = sum(1 for c in correlations if c.get('significant', False))
            strongest_correlation = max(correlations, key=lambda x: abs(x['correlation']))
            
            summary_text = f"**Advanced Statistical Analysis Complete**: Found {total_correlations} cross-metric correlations "
            summary_text += f"using multiple methods (Pearson, Spearman, Kendall). {significant_correlations} correlations "
            summary_text += f"are statistically significant (p < 0.05). "
            summary_text += f"The strongest relationship is a **{strongest_correlation['strength']} {strongest_correlation['direction']} correlation** "
            summary_text += f"({strongest_correlation['correlation']:.3f}) between "
            summary_text += f"**{strongest_correlation['column1'].replace('_', ' ').title()}** ({strongest_correlation['metric1'].upper()}) and "
            summary_text += f"**{strongest_correlation['column2'].replace('_', ' ').title()}** ({strongest_correlation['metric2'].upper()})."
            
            insights.append({
                "type": "summary",
                "text": summary_text,
                "statistics": {
                    "total_correlations": total_correlations,
                    "significant_correlations": significant_correlations,
                    "strongest_correlation": strongest_correlation['correlation']
                }
            })
            
            # Method comparison insights
            method_stats = {}
            for correlation in correlations:
                method = correlation.get('method', 'unknown')
                if method not in method_stats:
                    method_stats[method] = {'count': 0, 'significant': 0, 'strengths': []}
                method_stats[method]['count'] += 1
                if correlation.get('significant', False):
                    method_stats[method]['significant'] += 1
                method_stats[method]['strengths'].append(abs(correlation['correlation']))
            
            # Find best performing method
            best_method = max(method_stats.keys(), key=lambda m: method_stats[m]['significant'])
            best_method_stats = method_stats[best_method]
            
            method_text = f"**Method Performance Analysis**: {best_method.title()} correlation performed best, "
            method_text += f"finding {best_method_stats['significant']} statistically significant relationships "
            method_text += f"out of {best_method_stats['count']} total correlations "
            method_text += f"({best_method_stats['significant']/best_method_stats['count']*100:.1f}% significance rate). "
            
            if best_method == 'pearson':
                method_text += "Pearson correlation measures linear relationships and is most sensitive to linear patterns."
            elif best_method == 'spearman':
                method_text += "Spearman correlation captures monotonic relationships and is robust to outliers."
            elif best_method == 'kendall':
                method_text += "Kendall's tau is most robust to outliers and suitable for small samples."
            
            insights.append({
                "type": "method_analysis",
                "text": method_text,
                "best_method": best_method,
                "method_stats": method_stats
            })
            
            # Top correlations with detailed explanations
            top_correlations = sorted(correlations, key=lambda x: abs(x['correlation']), reverse=True)[:5]
            
            for i, corr in enumerate(top_correlations, 1):
                col1_clean = corr['column1'].replace(f"{corr['metric1']}_", "")
                col2_clean = corr['column2'].replace(f"{corr['metric2']}_", "")
                
                desc1 = get_column_description(col1_clean, corr['metric1'])
                desc2 = get_column_description(col2_clean, corr['metric2'])
                
                significance_text = "statistically significant" if corr.get('significant', False) else "not statistically significant"
                p_value_text = f" (p = {corr.get('p_value', 'N/A'):.4f})" if corr.get('p_value') is not None else ""
                
                insight_text = f"**#{i} Strongest Correlation** ({corr['method'].title()} method): "
                insight_text += f"**{corr['strength'].title()} {corr['direction']} correlation** ({corr['correlation']:.3f}) - {significance_text}{p_value_text}\n\n"
                insight_text += f"• **{corr['metric1'].upper()} - {col1_clean}**: {desc1 or 'Storage performance metric'}\n"
                insight_text += f"• **{corr['metric2'].upper()} - {col2_clean}**: {desc2 or 'Storage performance metric'}\n\n"
                
                if corr['direction'] == 'positive':
                    interpretation = f"When {col1_clean} in {corr['metric1'].upper()} increases, {col2_clean} in {corr['metric2'].upper()} also tends to increase. "
                else:
                    interpretation = f"When {col1_clean} in {corr['metric1'].upper()} increases, {col2_clean} in {corr['metric2'].upper()} tends to decrease. "
                
                interpretation += f"This relationship suggests these storage components are interconnected in their performance behavior."
                
                insight_text += f"**Interpretation**: {interpretation}"
                
                insights.append({
                    "type": "correlation_detail",
                    "rank": i,
                    "text": insight_text,
                    "correlation_data": corr,
                    "descriptions": {"desc1": desc1, "desc2": desc2}
                })
            
            # Lag analysis insights
            if method_comparison.get('lag_analysis', {}).get('lag_correlations'):
                lag_correlations = method_comparison['lag_analysis']['lag_correlations']
                if lag_correlations:
                    best_lag = max(lag_correlations, key=lambda x: abs(x['max_correlation']))
                    
                    lag_text = f"**Time-Series Lag Analysis**: Discovered time-delayed relationships between storage metrics. "
                    lag_text += f"The strongest lagged correlation ({best_lag['max_correlation']:.3f}) occurs between "
                    lag_text += f"{best_lag['metric1'].upper()} and {best_lag['metric2'].upper()} with a {abs(best_lag['best_lag'])}-period lag. "
                    lag_text += f"{best_lag['interpretation']} This indicates potential causal relationships and performance cascades."
                    
                    insights.append({
                        "type": "lag_analysis",
                        "text": lag_text,
                        "best_lag_correlation": best_lag
                    })
            
            return insights
            
        except Exception as e:
            logger.error(f"Failed to generate enhanced insights: {e}")
            return [{"type": "error", "text": f"Failed to generate insights: {str(e)}"}]

    def generate_spike_insights(self, spike_results: Dict[str, Any], selected_metrics: List[str], analysis_type: str = "cross_metric") -> List[Dict[str, Any]]:
        """
        Generate enhanced, readable insights from spike correlation analysis.
        """
        insights = []
        
        coincident_events = spike_results.get('coincident_events', [])
        summary = spike_results.get('summary', {})
        business_patterns = spike_results.get('business_patterns', {})
        
        # Summary insight
        total_spikes = summary.get('total_spikes', 0)
        coincident_count = len(coincident_events)
        
        if total_spikes == 0:
            insights.append({
                "type": "summary",
                "text": f"**No spikes detected** in the selected metrics ({', '.join(selected_metrics)}) during the analyzed time period. This suggests stable performance with no significant peaks or anomalies."
            })
            return insights
        
        # Generate different summary text based on analysis type
        if analysis_type == "single_metric":
            metric_name = selected_metrics[0].upper()
            summary_text = f"🔍 **Single Metric Analysis - {metric_name}**: Detected {total_spikes:,} spikes across {summary.get('columns_with_spikes', 0)} internal columns. "
            summary_text += f"Found {coincident_count} internal coincident events where multiple columns within {metric_name} spiked simultaneously. "
            summary_text += f"**Analysis Method**: Internal correlation analysis using 90th percentile threshold, examining column interdependencies within the {metric_name} storage metric."
        else:
            summary_text = f"🔗 **Cross-Metric Analysis**: Detected {total_spikes:,} spikes across {summary.get('columns_with_spikes', 0)} columns in {summary.get('metrics_with_spikes', 0)} metrics ({', '.join(m.upper() for m in selected_metrics)}). "
            summary_text += f"Found {coincident_count} cross-metric coincident events where multiple systems spiked within {summary.get('coincidence_window_periods', 3)} time periods of each other. "
            summary_text += f"**Analysis Method**: Cross-system correlation analysis using temporal alignment and spike detection."
        
        insights.append({
            "type": "summary", 
            "text": summary_text,
            "statistics": {
                "total_spikes": total_spikes,
                "coincident_events": coincident_count,
                "metrics_analyzed": len(selected_metrics)
            }
        })
        
        # Top coincident events
        if coincident_events:
            for i, event in enumerate(coincident_events[:5], 1):  # Top 5 events
                timestamp = event['primary_timestamp']
                spikes = event['spikes']
                metrics_involved = event['metrics_involved']
                max_ratio = event['max_spike_ratio']
                
                # Format event text based on analysis type
                if analysis_type == "single_metric":
                    columns_involved = list(set(s['column'].replace(f"{selected_metrics[0]}_", "") for s in spikes))
                    event_text = f"**Internal Correlation Event #{i}** ({timestamp.strftime('%Y-%m-%d %H:%M')}): "
                    event_text += f"**{len(spikes)} columns** within {selected_metrics[0].upper()} spiked simultaneously. "
                    event_text += f"Maximum spike was **{max_ratio:.1f}x** above baseline. Affected internal components: {', '.join(columns_involved[:4])}{' ...' if len(columns_involved) > 4 else ''}. "
                else:
                    event_text = f"**Cross-Metric Correlation Event #{i}** ({timestamp.strftime('%Y-%m-%d %H:%M')}): "
                    event_text += f"**{len(spikes)} spikes** across {len(metrics_involved)} metrics ({', '.join(m.upper() for m in metrics_involved)}). "
                    event_text += f"Maximum spike was **{max_ratio:.1f}x** above baseline. "
                
                # Describe which columns spiked with descriptions and methodology
                spike_descriptions = []
                methodology_details = []
                
                # Group by column to avoid duplicates
                unique_spikes = {}
                for spike in spikes:
                    col_name = spike['column']
                    if col_name not in unique_spikes or spike['spike_ratio'] > unique_spikes[col_name]['spike_ratio']:
                        unique_spikes[col_name] = spike
                
                for spike in list(unique_spikes.values())[:6]:  # Limit to 6 for readability
                    col_clean = spike['column'].replace(f"{spike['metric']}_", "")
                    from column_metadata import get_column_description
                    description = get_column_description(col_clean)
                    
                    if description and description != "Unknown column":
                        col_display = f"{col_clean} ({description})"
                    else:
                        col_display = col_clean
                    
                    baseline = spike.get('baseline', 0)
                    value = spike.get('value', 0)
                    ratio = spike['spike_ratio']
                    
                    spike_descriptions.append(f"**{spike['metric'].upper()}** {col_display} ({ratio:.1f}x)")
                    methodology_details.append(f"{spike['metric'].upper()} {col_clean}: value {value:.1f} vs baseline {baseline:.1f}")
                
                # Add methodology explanation
                methodology_text = f"**Analysis Method**: Used 90th percentile threshold for spike detection. Coincident events detected within {self.coincidence_window * 15}-minute window. Details: {' | '.join(methodology_details[:3])}"
                
                event_text += f"Affected columns: {', '.join(spike_descriptions)}"
                if len(unique_spikes) > 6:
                    event_text += f" (and {len(unique_spikes)-6} more)"
                event_text += f". {methodology_text}"
                
                insights.append({
                    "type": "spike_event",
                    "rank": i,
                    "text": event_text,
                    "event_data": event
                })
        
        # Business patterns
        if business_patterns:
            pattern_text = "**Business Pattern Analysis**: "
            
            # Weekend vs weekday analysis
            weekend_vs_weekday = business_patterns.get('weekend_vs_weekday', {})
            if weekend_vs_weekday:
                weekend_pct = (weekend_vs_weekday.get('weekend', 0) / max(1, sum(weekend_vs_weekday.values()))) * 100
                if weekend_pct > 60:
                    pattern_text += f"**{weekend_pct:.0f}% of spike events occur on weekends**, suggesting maintenance windows or batch processing impacts. "
                elif weekend_pct < 20:
                    pattern_text += f"**{weekend_pct:.0f}% of spikes occur on weekends** - most activity happens during business days. "
            
            # Peak hours
            peak_hours = business_patterns.get('peak_hours', [])
            if peak_hours:
                pattern_text += f"Peak spike hours: **{', '.join(peak_hours)}**. "
            
            # Peak days
            peak_days = business_patterns.get('peak_days', [])
            if peak_days:
                pattern_text += f"Most active days: **{', '.join(peak_days)}**."
            
            if len(pattern_text) > 30:  # Only add if we have meaningful content
                insights.append({
                    "type": "business_patterns",
                    "text": pattern_text,
                    "patterns_data": business_patterns
                })
        
        return insights
    
    def create_spike_visualizations(self, spike_results: Dict[str, Any], aligned_df: pd.DataFrame) -> Dict[str, str]:
        """
        Create enhanced visualizations for spike correlation analysis with interactive elements.
        """
        visualizations = {}
        
        try:
            # 1. Correlation Heatmap between all metric columns
            correlation_heatmap = self._create_correlation_heatmap(aligned_df)
            if correlation_heatmap:
                visualizations['correlation_heatmap'] = correlation_heatmap
            
            # 2. Spike Timeline Visualization (Enhanced)
            timeline_img = self._create_spike_timeline(spike_results, aligned_df)
            if timeline_img:
                visualizations['spike_timeline'] = timeline_img
            
            # 3. Business Pattern Charts
            business_pattern_img = self._create_business_pattern_chart(spike_results.get('business_patterns', {}))
            if business_pattern_img:
                visualizations['business_patterns'] = business_pattern_img
            
            # 4. Spike Summary Dashboard
            summary_img = self._create_spike_summary_chart(spike_results)
            if summary_img:
                visualizations['spike_summary'] = summary_img
            
            # 5. Distribution Analysis with Box Plots
            distribution_img = self._create_distribution_analysis(aligned_df, spike_results)
            if distribution_img:
                visualizations['distribution_analysis'] = distribution_img
            
            # 6. Lag Scatter Plots for Temporal Relationships
            lag_analysis_img = self._create_lag_scatter_plots(aligned_df)
            if lag_analysis_img:
                visualizations['lag_analysis'] = lag_analysis_img
                
            logger.info(f"Created {len(visualizations)} enhanced visualizations")
            return visualizations
            
        except Exception as e:
            logger.error(f"Failed to create spike visualizations: {e}")
            return {}
    
    def _create_correlation_heatmap(self, aligned_df: pd.DataFrame) -> Optional[str]:
        """Create an enhanced correlation heatmap between all metric columns."""
        try:
            import seaborn as sns
            
            # Calculate correlation matrix
            correlation_matrix = aligned_df.corr()
            
            # Create figure with larger size for better readability
            plt.figure(figsize=(16, 12))
            
            # Create mask for upper triangle to show only lower triangle
            mask = np.triu(np.ones_like(correlation_matrix, dtype=bool))
            
            # Create heatmap with enhanced styling
            heatmap = sns.heatmap(
                correlation_matrix,
                mask=mask,
                annot=True,
                cmap='RdYlBu_r',
                center=0,
                square=True,
                fmt='.2f',
                cbar_kws={"shrink": .8, "label": "Correlation Coefficient"},
                annot_kws={"size": 8}
            )
            
            # Customize the plot
            plt.title('Cross-Metric Column Correlation Heatmap\n(Pearson Correlation)', 
                     fontsize=16, fontweight='bold', pad=20)
            plt.xlabel('Metric Columns', fontsize=12, fontweight='bold')
            plt.ylabel('Metric Columns', fontsize=12, fontweight='bold')
            
            # Rotate labels for better readability
            plt.xticks(rotation=45, ha='right')
            plt.yticks(rotation=0)
            
            # Add grid for better readability
            heatmap.set_facecolor('white')
            
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=300, bbox_inches='tight', 
                       facecolor='white', edgecolor='none')
            buffer.seek(0)
            img_base64 = base64.b64encode(buffer.getvalue()).decode()
            plt.close()
            
            logger.info("Created correlation heatmap visualization")
            return img_base64
            
        except Exception as e:
            logger.error(f"Failed to create correlation heatmap: {e}")
            plt.close()
            return None
    
    def _create_distribution_analysis(self, aligned_df: pd.DataFrame, spike_results: Dict[str, Any]) -> Optional[str]:
        """Create box plots for distribution analysis across metrics."""
        try:
            # Get columns with spikes for better analysis
            spike_columns = list(spike_results.get('spike_events', {}).keys())[:12]  # Limit to 12 for readability
            
            if not spike_columns:
                logger.warning("No spike columns found for distribution analysis")
                return None
            
            # Create figure with subplots
            n_cols = 4
            n_rows = max(1, (len(spike_columns) + n_cols - 1) // n_cols)
            
            fig, axes = plt.subplots(n_rows, n_cols, figsize=(20, 5 * n_rows))
            if n_rows == 1:
                axes = [axes] if n_cols == 1 else axes
            else:
                axes = axes.flatten()
            
            # Create box plots for each column
            for i, col in enumerate(spike_columns):
                if col in aligned_df.columns:
                    # Create box plot
                    axes[i].boxplot(aligned_df[col].dropna(), patch_artist=True,
                                   boxprops=dict(facecolor='lightblue', alpha=0.7),
                                   medianprops=dict(color='red', linewidth=2))
                    
                    # Customize subplot
                    axes[i].set_title(f'{col}', fontsize=10, fontweight='bold')
                    axes[i].set_ylabel('Value', fontsize=9)
                    axes[i].grid(True, alpha=0.3)
                    
                    # Add statistical annotations
                    stats = aligned_df[col].describe()
                    axes[i].text(0.02, 0.98, f'Mean: {stats["mean"]:.2f}\nStd: {stats["std"]:.2f}', 
                               transform=axes[i].transAxes, verticalalignment='top',
                               bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8),
                               fontsize=8)
            
            # Hide empty subplots
            for i in range(len(spike_columns), len(axes)):
                axes[i].axis('off')
            
            plt.suptitle('Distribution Analysis of High-Spike Columns', fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=300, bbox_inches='tight',
                       facecolor='white', edgecolor='none')
            buffer.seek(0)
            img_base64 = base64.b64encode(buffer.getvalue()).decode()
            plt.close()
            
            logger.info("Created distribution analysis visualization")
            return img_base64
            
        except Exception as e:
            logger.error(f"Failed to create distribution analysis: {e}")
            plt.close()
            return None
    
    def _create_lag_scatter_plots(self, aligned_df: pd.DataFrame) -> Optional[str]:
        """Create lag scatter plots to identify temporal relationships."""
        try:
            # Find top correlated pairs for lag analysis
            correlation_matrix = aligned_df.corr()
            
            # Get top correlation pairs (excluding self-correlations)
            correlations = []
            for i, col1 in enumerate(correlation_matrix.columns):
                for j, col2 in enumerate(correlation_matrix.columns):
                    if i < j:  # Avoid duplicates and self-correlation
                        corr_val = correlation_matrix.loc[col1, col2]
                        if not pd.isna(corr_val) and abs(corr_val) > 0.3:  # Significant correlation
                            correlations.append((col1, col2, corr_val))
            
            # Sort by absolute correlation and take top 6 pairs
            correlations.sort(key=lambda x: abs(x[2]), reverse=True)
            top_pairs = correlations[:6]
            
            if not top_pairs:
                logger.warning("No significant correlations found for lag analysis")
                return None
            
            # Create lag plots
            fig, axes = plt.subplots(2, 3, figsize=(18, 12))
            axes = axes.flatten()
            
            for i, (col1, col2, corr) in enumerate(top_pairs):
                # Create lag scatter plot (lag-1)
                data1 = aligned_df[col1].dropna()
                data2 = aligned_df[col2].dropna()
                
                # Align data for lag analysis
                min_len = min(len(data1), len(data2))
                if min_len > 1:
                    x_data = data1.iloc[:-1].values  # t
                    y_data = data2.iloc[1:].values   # t+1 (lag-1)
                    
                    # Remove any remaining NaN values
                    mask = ~(pd.isna(x_data) | pd.isna(y_data))
                    x_clean = x_data[mask]
                    y_clean = y_data[mask]
                    
                    if len(x_clean) > 10:  # Enough data points
                        axes[i].scatter(x_clean, y_clean, alpha=0.6, s=20, color='steelblue')
                        
                        # Add trend line
                        if len(x_clean) > 2:
                            z = np.polyfit(x_clean, y_clean, 1)
                            p = np.poly1d(z)
                            axes[i].plot(x_clean, p(x_clean), "r--", alpha=0.8, linewidth=2)
                        
                        # Customize subplot
                        axes[i].set_xlabel(f'{col1} (t)', fontsize=9)
                        axes[i].set_ylabel(f'{col2} (t+1)', fontsize=9)
                        axes[i].set_title(f'Lag Analysis\nCorr: {corr:.3f}', fontsize=10, fontweight='bold')
                        axes[i].grid(True, alpha=0.3)
                    else:
                        axes[i].text(0.5, 0.5, 'Insufficient\nData', ha='center', va='center',
                                   transform=axes[i].transAxes, fontsize=12)
                        axes[i].set_title(f'{col1} vs {col2}', fontsize=10)
                else:
                    axes[i].text(0.5, 0.5, 'No Data\nAvailable', ha='center', va='center',
                               transform=axes[i].transAxes, fontsize=12)
                    axes[i].set_title(f'{col1} vs {col2}', fontsize=10)
            
            plt.suptitle('Lag Scatter Plots - Temporal Relationships (1-Period Lag)', 
                        fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=300, bbox_inches='tight',
                       facecolor='white', edgecolor='none')
            buffer.seek(0)
            img_base64 = base64.b64encode(buffer.getvalue()).decode()
            plt.close()
            
            logger.info("Created lag scatter plots visualization")
            return img_base64
            
        except Exception as e:
            logger.error(f"Failed to create lag scatter plots: {e}")
            plt.close()
            return None
    
    def _create_spike_timeline(self, spike_results: Dict[str, Any], aligned_df: pd.DataFrame) -> Optional[str]:
        """Create a timeline visualization of spike events."""
        try:
            coincident_events = spike_results.get('coincident_events', [])
            if not coincident_events:
                return None
                
            plt.figure(figsize=(15, 8))
            
            # Plot timeline of events
            timestamps = [event['primary_timestamp'] for event in coincident_events[:20]]  # Top 20 events
            y_positions = list(range(len(timestamps)))
            spike_ratios = [event['max_spike_ratio'] for event in coincident_events[:20]]
            
            # Create scatter plot with size based on spike ratio
            scatter = plt.scatter(timestamps, y_positions, 
                                s=[ratio * 50 for ratio in spike_ratios],
                                c=spike_ratios, cmap='Reds', alpha=0.7)
            
            plt.colorbar(scatter, label='Max Spike Ratio')
            plt.xlabel('Time')
            plt.ylabel('Event Rank')
            plt.title('Timeline of Coincident Spike Events\n(Size and color indicate spike magnitude)')
            plt.grid(True, alpha=0.3)
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create spike timeline: {e}")
            plt.close()
            return None
    
    def _create_business_pattern_chart(self, business_patterns: Dict[str, Any]) -> Optional[str]:
        """Create business pattern visualization."""
        try:
            if not business_patterns:
                return None
                
            fig, ((ax1, ax2), (ax3, ax4)) = plt.subplots(2, 2, figsize=(15, 12))
            
            # 1. Weekday distribution
            weekday_dist = business_patterns.get('weekday_distribution', {})
            if weekday_dist:
                days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
                counts = [weekday_dist.get(day, 0) for day in days]
                bars = ax1.bar(days, counts, color=['#3498db' if day not in ['Saturday', 'Sunday'] else '#e74c3c' for day in days])
                ax1.set_title('Spike Events by Day of Week')
                ax1.set_ylabel('Number of Events')
                plt.setp(ax1.get_xticklabels(), rotation=45)
            
            # 2. Hour distribution
            hour_dist = business_patterns.get('hour_distribution', {})
            if hour_dist:
                hours = sorted(hour_dist.keys())
                counts = [hour_dist[hour] for hour in hours]
                ax2.bar(hours, counts, color='#2ecc71')
                ax2.set_title('Spike Events by Hour of Day')
                ax2.set_xlabel('Hour')
                ax2.set_ylabel('Number of Events')
            
            # 3. Weekend vs Weekday pie chart
            weekend_vs_weekday = business_patterns.get('weekend_vs_weekday', {})
            if weekend_vs_weekday:
                labels = ['Weekday', 'Weekend']
                sizes = [weekend_vs_weekday.get('weekday', 0), weekend_vs_weekday.get('weekend', 0)]
                colors = ['#3498db', '#e74c3c']
                ax3.pie(sizes, labels=labels, colors=colors, autopct='%1.1f%%', startangle=90)
                ax3.set_title('Weekend vs Weekday Distribution')
            
            # 4. Daily spike counts over time
            daily_counts = business_patterns.get('daily_spike_counts', {})
            if daily_counts:
                dates = sorted(daily_counts.keys())
                counts = [daily_counts[date] for date in dates]
                date_objects = [pd.to_datetime(date) for date in dates]
                ax4.plot(date_objects, counts, marker='o', linewidth=2, markersize=4, color='#9b59b6')
                ax4.set_title('Daily Spike Event Frequency')
                ax4.set_xlabel('Date')
                ax4.set_ylabel('Number of Events')
                plt.setp(ax4.get_xticklabels(), rotation=45)
            
            plt.suptitle('Business Pattern Analysis of Spike Events', fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create business pattern chart: {e}")
            plt.close()
            return None
    
    def _create_spike_summary_chart(self, spike_results: Dict[str, Any]) -> Optional[str]:
        """Create spike analysis summary chart."""
        try:
            summary = spike_results.get('summary', {})
            coincident_events = spike_results.get('coincident_events', [])
            
            if not summary:
                return None
                
            fig, ((ax1, ax2), (ax3, ax4)) = plt.subplots(2, 2, figsize=(15, 12))
            
            # 1. Summary statistics
            summary_text = f"""
Spike Detection Summary:
• Total Spikes: {summary.get('total_spikes', 0):,}
• Columns with Spikes: {summary.get('columns_with_spikes', 0)}
• Metrics with Spikes: {summary.get('metrics_with_spikes', 0)}
• Coincident Events: {len(coincident_events)}
• Analysis Method: {summary.get('analysis_method', 'N/A')}
• Spike Threshold: {summary.get('spike_threshold_multiplier', 2.0)}x baseline
• Rolling Window: {summary.get('rolling_window', 20)} periods
            """
            ax1.text(0.1, 0.5, summary_text, transform=ax1.transAxes, fontsize=12,
                    verticalalignment='center', bbox=dict(boxstyle="round,pad=0.5", 
                    facecolor="lightblue", alpha=0.8))
            ax1.set_xlim(0, 1)
            ax1.set_ylim(0, 1)
            ax1.axis('off')
            ax1.set_title('Analysis Summary')
            
            # 2. Spike events by metric
            if coincident_events:
                metric_counts = {}
                for event in coincident_events:
                    for metric in event['metrics_involved']:
                        metric_counts[metric] = metric_counts.get(metric, 0) + 1
                
                if metric_counts:
                    metrics = list(metric_counts.keys())
                    counts = list(metric_counts.values())
                    ax2.bar(metrics, counts, color='#e67e22')
                    ax2.set_title('Coincident Events by Metric')
                    ax2.set_ylabel('Number of Events')
                    plt.setp(ax2.get_xticklabels(), rotation=45)
            
            # 3. Spike magnitude distribution
            if coincident_events:
                spike_ratios = [event['max_spike_ratio'] for event in coincident_events]
                ax3.hist(spike_ratios, bins=15, color='#8e44ad', alpha=0.7, edgecolor='black')
                ax3.set_title('Distribution of Spike Magnitudes')
                ax3.set_xlabel('Spike Ratio (x baseline)')
                ax3.set_ylabel('Frequency')
                ax3.axvline(np.mean(spike_ratios), color='red', linestyle='--', 
                           label=f'Mean: {np.mean(spike_ratios):.1f}x')
                ax3.legend()
            
            # 4. Event complexity (number of metrics involved)
            if coincident_events:
                complexity_counts = {}
                for event in coincident_events:
                    metric_count = len(event['metrics_involved'])
                    complexity_counts[metric_count] = complexity_counts.get(metric_count, 0) + 1
                
                if complexity_counts:
                    complexities = sorted(complexity_counts.keys())
                    counts = [complexity_counts[c] for c in complexities]
                    ax4.bar(complexities, counts, color='#16a085')
                    ax4.set_title('Event Complexity Distribution')
                    ax4.set_xlabel('Number of Metrics Involved')
                    ax4.set_ylabel('Number of Events')
            
            plt.suptitle('Spike Correlation Analysis Dashboard', fontsize=16, fontweight='bold')
            plt.tight_layout()
            
            # Convert to base64
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.read()).decode()
            plt.close()
            
            return image_base64
            
        except Exception as e:
            logger.error(f"Failed to create spike summary chart: {e}")
            plt.close()
            return None

    def prepare_single_metric_analysis(self, metric_data: pd.DataFrame, metric_name: str) -> pd.DataFrame:
        """
        Prepare data for single metric internal analysis.
        Focus on relationships between columns within the same metric.
        """
        try:
            logger.info(f"Preparing single metric analysis for {metric_name}")
            
            # Ensure TIMESTAMP is available for indexing
            if 'TIMESTAMP' not in metric_data.columns:
                logger.error(f"TIMESTAMP column missing for {metric_name}")
                return pd.DataFrame()
            
            # Set timestamp as index
            df_clean = metric_data.dropna(subset=['TIMESTAMP']).copy()
            df_clean = df_clean.set_index('TIMESTAMP')
            
            # Filter to analysis columns only (exclude IDs, metadata)
            analysis_columns = []
            for col in df_clean.columns:
                if (not self.is_column_excluded(col) and 
                    pd.api.types.is_numeric_dtype(df_clean[col])):
                    try:
                        var_val = df_clean[col].var()
                        if var_val > 0:  # Must have variation
                            analysis_columns.append(col)
                    except (TypeError, ValueError):
                        continue
            
            if len(analysis_columns) < 2:
                logger.warning(f"Insufficient analysis columns for {metric_name}: {len(analysis_columns)}")
                return pd.DataFrame()
            
            # Return data with analysis columns only, prefixed with metric name
            result_df = df_clean[analysis_columns].copy()
            result_df.columns = [f"{metric_name}_{col}" for col in result_df.columns]
            
            logger.info(f"Single metric analysis prepared: {len(result_df)} rows, {len(analysis_columns)} columns")
            return result_df
            
        except Exception as e:
            logger.error(f"Failed to prepare single metric analysis: {e}")
            return pd.DataFrame()
    
    def calculate_single_metric_spike_correlations(self, aligned_df: pd.DataFrame, metric_name: str) -> Dict[str, Any]:
        """
        Calculate spike correlations within a single metric (internal column relationships).
        """
        try:
            logger.info(f"Starting single metric spike analysis for {metric_name} on {len(aligned_df)} rows, {len(aligned_df.columns)} columns")
            
            # Step 1: Detect spikes in all columns
            all_spikes = self.detect_all_spikes(aligned_df)
            
            if not all_spikes:
                logger.warning(f"No spikes detected in {metric_name}")
                return {
                    'spike_events': {},
                    'coincident_events': [],
                    'business_patterns': {},
                    'summary': {
                        'total_spikes': 0,
                        'columns_with_spikes': 0,
                        'metrics_with_spikes': 1,
                        'analysis_type': 'single_metric_internal'
                    }
                }
            
            # Step 2: Find internal coincident spikes (columns spiking together within the metric)
            coincident_events = self.find_internal_coincident_spikes(all_spikes, metric_name)
            
            # Step 3: Analyze business patterns 
            business_patterns = self.analyze_business_patterns(aligned_df, coincident_events)
            
            # Step 4: Calculate internal correlations between columns
            correlation_matrix = aligned_df.corr()
            
            # Summary statistics
            total_spikes = sum(len(df) for df in all_spikes.values())
            summary = {
                'total_spikes': total_spikes,
                'columns_with_spikes': len(all_spikes),
                'metrics_with_spikes': 1,
                'coincident_events': len(coincident_events),
                'analysis_type': 'single_metric_internal',
                'metric_name': metric_name,
                'correlation_matrix_shape': correlation_matrix.shape
            }
            
            logger.info(f"Single metric analysis complete: {total_spikes} total spikes, {len(coincident_events)} internal coincident events")
            
            return {
                'spike_events': all_spikes,
                'coincident_events': coincident_events,
                'business_patterns': business_patterns,
                'correlation_matrix': correlation_matrix,
                'summary': summary,
                'analysis_summary': {
                    **summary,
                    'method': 'single_metric_internal_spike_analysis'
                }
            }
            
        except Exception as e:
            logger.error(f"Failed to calculate single metric spike correlations: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return {'spike_events': {}, 'coincident_events': [], 'business_patterns': {}, 'summary': {}}
    
    def find_internal_coincident_spikes(self, all_spikes: Dict[str, pd.DataFrame], metric_name: str) -> List[Dict[str, Any]]:
        """
        Find spikes that occur simultaneously within columns of the same metric.
        """
        coincident_events = []
        
        # Get all spike events with timestamps (internal to the metric)
        all_spike_events = []
        for col, spikes_df in all_spikes.items():
            for _, spike in spikes_df.iterrows():
                all_spike_events.append({
                    'timestamp': spike['timestamp'],
                    'column': spike['column'],
                    'metric': metric_name,  # All belong to same metric
                    'value': spike['value'],
                    'spike_ratio': spike['spike_ratio'],
                    'baseline': spike['baseline']
                })
        
        # Sort by timestamp
        all_spike_events.sort(key=lambda x: x['timestamp'])
        
        logger.info(f"Analyzing {len(all_spike_events)} internal spike events for coincidences in {metric_name}")
        
        # Find internal coincident spikes (multiple columns spiking at same time)
        for i, spike1 in enumerate(all_spike_events):
            coincident_group = [spike1]
            
            # Look for other columns spiking within the coincidence window
            for j, spike2 in enumerate(all_spike_events[i+1:], i+1):
                time_diff = abs((spike2['timestamp'] - spike1['timestamp']).total_seconds() / 60)  # minutes
                
                # If beyond window, break
                if time_diff > self.coincidence_window * 15:  # 15-minute intervals
                    break
                
                # Include spikes from different columns (internal correlation)
                if spike1['column'] != spike2['column']:
                    coincident_group.append(spike2)
            
            # Deduplicate by column - keep highest spike for each column
            column_best_spikes = {}
            for spike in coincident_group:
                col = spike['column']
                if col not in column_best_spikes or spike['spike_ratio'] > column_best_spikes[col]['spike_ratio']:
                    column_best_spikes[col] = spike
            
            deduplicated_group = list(column_best_spikes.values())
            
            # If we found internal coincidences (multiple columns spiked together)
            if len(deduplicated_group) > 1:
                coincident_events.append({
                    'primary_timestamp': spike1['timestamp'],
                    'time_window_minutes': self.coincidence_window * 15,
                    'spike_count': len(deduplicated_group),
                    'metrics_involved': [metric_name],  # Single metric
                    'columns_involved': [s['column'] for s in deduplicated_group],
                    'spikes': deduplicated_group,
                    'max_spike_ratio': max(s['spike_ratio'] for s in deduplicated_group),
                    'primary_spike': spike1,
                    'analysis_type': 'internal'
                })
        
        # Remove duplicates and sort by significance
        unique_events = {}
        for event in coincident_events:
            key = f"{event['primary_timestamp']}_{len(event['spikes'])}"
            if key not in unique_events or event['max_spike_ratio'] > unique_events[key]['max_spike_ratio']:
                unique_events[key] = event
        
        final_events = list(unique_events.values())
        final_events.sort(key=lambda x: x['max_spike_ratio'], reverse=True)
        
        logger.info(f"Found {len(final_events)} internal coincident spike events in {metric_name}")
        
        return final_events[:20]  # Limit to top 20 most significant internal events

# Global instance
correlation_analyzer = SpikeCorrelationAnalyzer()
