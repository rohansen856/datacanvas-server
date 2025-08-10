#!/usr/bin/env python3
# DataCanvas – Constant GUI Frame – Version 01.02
# Adds a mid action strip (under main area): Load CSV / Load Folder + Promote buttons.
# Keeps constant layout; bottom tools unchanged.

import os, sys, re, json, zipfile, hashlib, warnings
from datetime import datetime
import pandas as pd
import numpy as np
warnings.filterwarnings("ignore", category=pd.errors.DtypeWarning)

# ---- Matplotlib with PySide6 backend ----
import matplotlib as mpl
from matplotlib.backends.backend_qt import qt_compat
qt_compat.QT_API = qt_compat.QT_API_PYSIDE6
mpl.use("QtAgg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qt5agg import NavigationToolbar2QT as NavToolbar

# ---- Qt ----
from PySide6.QtCore import Qt, Signal, QObject, QSize, QStringListModel
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QListWidget, QListWidgetItem, QLineEdit, QTextEdit,
    QTableWidget, QTableWidgetItem, QSplitter, QGroupBox, QCheckBox, QComboBox,
    QToolBar, QStyle, QDialog, QDialogButtonBox, QCompleter, QFileDialog, QSpinBox,
    QMessageBox, QInputDialog
)

# --------------------------------------------------------------------------------------
for d in ["governed_views", "archives", "projects"]:
    os.makedirs(d, exist_ok=True)

# ======================================================================================
# Data Manager
# ======================================================================================
class DataManager(QObject):
    data_changed = Signal(object)
    summary_changed = Signal(str)

    def __init__(self):
        super().__init__()
        self._df = pd.DataFrame()
        self._heatmap = True
        self._where = "Home"
        self._lineage = {"source": "", "notes": ""}

    @property
    def df(self): return self._df

    @df.setter
    def df(self, value: pd.DataFrame):
        self._df = value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()
        self.data_changed.emit(self._df)
        self._push_summary()

    def set_section(self, name: str):
        self._where = name
        self._push_summary()

    def set_heatmap(self, on: bool): self._heatmap = bool(on)
    def heatmap_on(self) -> bool: return self._heatmap

    def set_lineage(self, **kw): self._lineage.update(kw)
    def lineage(self): return dict(self._lineage)

    def _push_summary(self):
        df = self._df
        if df is None or df.empty:
            self.summary_changed.emit(f"No data loaded.\n\nYou are in: {self._where}\nOpen a CSV or folder to start.")
            return
        tcounts = df.dtypes.astype(str).value_counts()
        lines = [f"Rows: {len(df):,}   Columns: {len(df.columns)}", ""]
        lines.append("Column types:")
        for t, n in tcounts.items(): lines.append(f" • {t}: {n}")
        num = df.select_dtypes(include="number")
        if not num.empty:
            lines += ["", f"Numeric columns: {len(num.columns)}",
                      f"Missing numeric values: {int(num.isna().sum().sum()):,}"]
        lines += ["", f"You are in: {self._where}",
                  "All bottom tools act on the center data."]
        self.summary_changed.emit("\n".join(lines))

MANAGER = DataManager()

# ======================================================================================
# Helpers
# ======================================================================================
_VALID_IDENT = re.compile(r"^[A-Za-z_]\w*$")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")

def _needs_quotes(name: str) -> bool: return not bool(_VALID_IDENT.match(name))
def auto_quote(expr: str, columns: list[str]) -> str:
    out = expr
    for col in sorted(columns, key=len, reverse=True):
        if _needs_quotes(col):
            out = re.sub(rf"(?<!`)({re.escape(col)})(?!`)", r"`\1`", out)
    return out
def percents_to_fractions(expr: str) -> str: return _PERCENT.sub(lambda m: f"({m.group(1)}/100)", expr)
def inject_median(expr: str, df: pd.DataFrame) -> str:
    def sub(m):
        c = m.group(1).strip()
        if c in df.columns:
            try: val = pd.to_numeric(df[c], errors="coerce").median(skipna=True)
            except Exception: return m.group(0)
            return str(float(val))
        return m.group(0)
    return re.sub(r"\bmedian\s*\(\s*([A-Za-z_]\w*)\s*\)", sub, expr, flags=re.I)

def apply_command(df: pd.DataFrame, cmd: str):
    if df is None or df.empty: return df, "No data."
    expr = cmd.strip()
    if not expr: return df, "Empty command."
    expr = percents_to_fractions(expr)
    expr = auto_quote(expr, list(df.columns))
    expr = inject_median(expr, df)
    if "=" in expr:
        try:
            new_col, rhs = [x.strip() for x in expr.split("=", 1)]
            out = df.copy()
            out[new_col] = out.eval(rhs)
            return out, f"Derived: {new_col}"
        except Exception as e:
            return df, f"Derive error: {e}"
    try:
        mask = df.eval(expr)
        if mask.dtype is not bool and mask.dtype != bool:
            return df, "Filter expression did not evaluate to boolean."
        return df[mask].copy(), "Filtered."
    except Exception as e:
        try: return df.query(expr, engine="python").copy(), "Filtered."
        except Exception as e2: return df, f"Filter error: {e} | {e2}"

def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(8192), b""): h.update(b)
    return h.hexdigest()

def export_governed_csv(df: pd.DataFrame, purpose: str, lineage: dict) -> str:
    if df is None or df.empty: raise ValueError("No data to export.")
    if not purpose or len(purpose.strip()) < 10: raise ValueError("Purpose must be at least 10 characters.")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    view_dir = os.path.join("governed_views", f"view_{ts}")
    os.makedirs(view_dir, exist_ok=True)
    data_path = os.path.join(view_dir, "dataset.csv")
    df.to_csv(data_path, index=False)
    open(os.path.join(view_dir, "purpose.txt"), "w", encoding="utf-8").write(
        purpose.strip() + "\n\n--- Lineage ---\n" + json.dumps(lineage or {}, indent=2, default=str)
    )
    digest = sha256_file(data_path)
    open(os.path.join(view_dir, "hash.sha256"), "w").write(digest)
    mani_path = os.path.join("governed_views", "export_manifest.json")
    manifest = json.load(open(mani_path)) if os.path.exists(mani_path) else []
    manifest.append({"timestamp": ts, "file": data_path, "hash": digest,
                     "purpose": purpose, "lineage": lineage, "format": "csv"})
    json.dump(manifest, open(mani_path, "w"), indent=2, default=str)
    return view_dir

def archive_governed():
    if not os.path.exists("governed_views"): raise FileNotFoundError("No governed_views directory.")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    zname = os.path.join("archives", f"DataCanvas_Archive_{ts}.zip")
    with zipfile.ZipFile(zname, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk("governed_views"):
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.relpath(full, start="governed_views"))
    return zname

def save_snapshot(df: pd.DataFrame, label: str) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fn = os.path.join("projects", f"{label}_{ts}.csv")
    df.to_csv(fn, index=False)
    return fn

# ======================================================================================
# DInf + chart popups
# ======================================================================================
class DinfDialog(QDialog):
    def __init__(self, df: pd.DataFrame, parent=None, title="DInf – Insights"):
        super().__init__(parent); self.setWindowTitle(title); self.resize(900, 600)
        v = QVBoxLayout(self)
        self.canvas = FigureCanvas(plt.figure())
        v.addWidget(NavToolbar(self.canvas, self)); v.addWidget(self.canvas, 1)
        self.txt = QTextEdit(); self.txt.setReadOnly(True); v.addWidget(self.txt, 1)
        QDialogButtonBox(QDialogButtonBox.Close, parent=self).rejected.connect(self.reject)
        self.render(df)
    def render(self, df: pd.DataFrame):
        if df is None or df.empty: self.txt.setText("No data loaded.")
        else:
            dts = df.dtypes.astype(str).value_counts()
            lines = [f"Rows: {len(df):,} | Cols: {len(df.columns)}", "", "Types:"]
            for t, n in dts.items(): lines.append(f" • {t}: {n}")
            self.txt.setText("\n".join(lines))
        plt.clf(); fig, ax = plt.subplots(figsize=(7,4))
        num = df.select_dtypes(include="number") if df is not None else pd.DataFrame()
        if not num.empty:
            keep = num.var().sort_values(ascending=False).index[:min(10, len(num.columns))]
            corr = num[keep].corr()
            im = ax.imshow(corr.values, cmap="coolwarm", vmin=-1, vmax=1, origin="lower", aspect="auto")
            ax.set_xticks(range(len(keep))); ax.set_yticks(range(len(keep)))
            ax.set_xticklabels(keep, rotation=45, ha="right"); ax.set_yticklabels(keep)
            ax.set_title("Correlation (r)"); fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        else:
            ax.text(0.2,0.5,"No numeric columns", transform=ax.transAxes); ax.axis("off")
        fig.tight_layout(); self.canvas.figure = fig; self.canvas.draw()

def popup_scatter(df, x, y, parent=None, title=None):
    if df is None or df.empty: return
    plt.clf(); fig, ax = plt.subplots(figsize=(8,5))
    ax.scatter(df[x], df[y]); ax.set_xlabel(x); ax.set_ylabel(y); ax.set_title(title or f"{x} vs {y}"); fig.tight_layout()
    dlg=QDialog(parent); dlg.setWindowTitle(title or "Scatter"); v=QVBoxLayout(dlg)
    canv=FigureCanvas(fig); v.addWidget(NavToolbar(canv, dlg)); v.addWidget(canv)
    QDialogButtonBox(QDialogButtonBox.Close, parent=dlg).rejected.connect(dlg.reject); dlg.exec()

def popup_bar(df, label_col, value_col, n=20, parent=None, title=None):
    if df is None or df.empty: return
    top=df[[label_col,value_col]].dropna().nlargest(n,value_col)
    plt.clf(); fig,ax=plt.subplots(figsize=(9,5))
    ax.bar(top[label_col].astype(str), top[value_col]); ax.set_xticklabels(top[label_col].astype(str), rotation=45, ha="right")
    ax.set_ylabel(value_col); ax.set_title(title or f"Top {n} by {value_col}"); fig.tight_layout()
    dlg=QDialog(parent); dlg.setWindowTitle(title or "Bar"); v=QVBoxLayout(dlg)
    canv=FigureCanvas(fig); v.addWidget(NavToolbar(canv, dlg)); v.addWidget(canv)
    QDialogButtonBox(QDialogButtonBox.Close, parent=dlg).rejected.connect(dlg.reject); dlg.exec()

def popup_heatmap(df_num, parent=None, title="Correlation Heatmap"):
    if df_num is None or df_num.empty: return
    var=df_num.var().sort_values(ascending=False); keep=var.index[:min(18,len(var))].tolist()
    corr=df_num[keep].corr(); k=len(keep)
    plt.clf(); fig,ax=plt.subplots(figsize=(max(8,0.55*k), max(6,0.55*k)))
    im=ax.imshow(corr.values, cmap="coolwarm", vmin=-1, vmax=1, origin="lower", aspect="auto")
    ax.set_xticks(range(k)); ax.set_yticks(range(k))
    ax.set_xticklabels(keep, rotation=45, ha="right"); ax.set_yticklabels(keep)
    ax.set_title(title); fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    if k<=12:
        for i in range(k):
            for j in range(k):
                ax.text(j,i,f"{corr.iat[i,j]:.2f}", ha="center", va="center", fontsize=8)
    fig.tight_layout()
    dlg=QDialog(parent); dlg.setWindowTitle(title); v=QVBoxLayout(dlg)
    canv=FigureCanvas(fig); v.addWidget(NavToolbar(canv, dlg)); v.addWidget(canv)
    QDialogButtonBox(QDialogButtonBox.Close, parent=dlg).rejected.connect(dlg.reject); dlg.exec()

# ======================================================================================
# Main data table
# ======================================================================================
class MainDataArea(QWidget):
    def __init__(self):
        super().__init__()
        self.table = QTableWidget(); self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        lay=QVBoxLayout(self); lay.addWidget(self.table)
        MANAGER.data_changed.connect(self.refresh)
    def refresh(self, df: pd.DataFrame):
        self.table.clear()
        if df is None or df.empty:
            self.table.setRowCount(0); self.table.setColumnCount(0); return
        prev=df.head(1000)
        self.table.setRowCount(len(prev)); self.table.setColumnCount(len(prev.columns))
        self.table.setHorizontalHeaderLabels(prev.columns.astype(str).tolist())
        for i in range(len(prev)):
            for j in range(len(prev.columns)):
                self.table.setItem(i,j,QTableWidgetItem(str(prev.iloc[i,j])))
        self.table.resizeColumnsToContents()

# ======================================================================================
# Right panel
# ======================================================================================
class RightInsightsPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.text=QTextEdit(); self.text.setReadOnly(True)
        self.btn=QPushButton("Open DInf (popup)"); self.btn.clicked.connect(lambda: DinfDialog(MANAGER.df, self).exec())
        v=QVBoxLayout(self); v.addWidget(QLabel("<b>Global Summary / Intelligence</b>")); v.addWidget(self.text,1); v.addWidget(self.btn)
        MANAGER.summary_changed.connect(self.text.setPlainText)

# ======================================================================================
# Bottom tools
# ======================================================================================
class BottomTools(QWidget):
    def __init__(self):
        super().__init__()
        # left
        self.col_search=QLineEdit(); self.col_search.setPlaceholderText("Search columns…")
        self.col_list=QListWidget(); self.col_list.setSelectionMode(QListWidget.MultiSelection)
        self.chk_show_only=QCheckBox("Show only selected (preview)")
        self.btn_select_all=QPushButton("Select All"); self.btn_clear=QPushButton("Clear")
        self.btn_apply_view=QPushButton("Apply to view (non-destructive)")
        self.btn_commit_cols=QPushButton("Commit selected columns (destructive)")
        self.row_start=QSpinBox(); self.row_start.setRange(1,10**9); self.row_start.setValue(1)
        self.row_end=QSpinBox(); self.row_end.setRange(1,10**9); self.row_end.setValue(1000)
        self.topn_col=QComboBox(); self.topn_col.addItem("(none)")
        self.topn_n=QSpinBox(); self.topn_n.setRange(1,100000); self.topn_n.setValue(100)
        self.btn_commit_rows=QPushButton("Commit Row Range / TopN")
        self.btn_save_new=QPushButton("Save as New Dataset (snapshot)")
        left=QGroupBox("Row / Column Filters"); L=QVBoxLayout(left)
        L.addWidget(self.col_search); L.addWidget(self.col_list,1)
        r1=QHBoxLayout(); [r1.addWidget(w) for w in (self.chk_show_only,self.btn_select_all,self.btn_clear,self.btn_apply_view)]; L.addLayout(r1)
        r2=QHBoxLayout()
        r2.addWidget(QLabel("Rows: from")); r2.addWidget(self.row_start); r2.addWidget(QLabel("to")); r2.addWidget(self.row_end)
        r2.addSpacing(16); r2.addWidget(QLabel("TopN by")); r2.addWidget(self.topn_col); r2.addWidget(self.topn_n); r2.addWidget(self.btn_commit_rows)
        L.addLayout(r2); L.addWidget(self.btn_commit_cols); L.addWidget(self.btn_save_new)

        # right
        self.cmd=QLineEdit(); self.cmd.setPlaceholderText("Command/Formula: new = a + b | value >= 10% | col >= median(col)")
        self.completer=QCompleter(); self.completer.setCaseSensitivity(Qt.CaseInsensitive); self.cmd.setCompleter(self.completer)
        self.btn_run=QPushButton("Run")
        self.btn_scatter=QPushButton("Scatter (popup)"); self.btn_bar=QPushButton("Bar (popup)")
        self.btn_heatmap=QPushButton("Heatmap (popup)"); self.chk_heatmap=QCheckBox("Enable Heatmap"); self.chk_heatmap.setChecked(True)
        right=QGroupBox("Formulas / SORT / SEARCH / RegEx"); R=QVBoxLayout(right)
        rc=QHBoxLayout(); rc.addWidget(self.cmd,1); rc.addWidget(self.btn_run); R.addLayout(rc)
        rv=QHBoxLayout(); [rv.addWidget(w) for w in (self.btn_scatter,self.btn_bar,self.btn_heatmap)]; rv.addStretch(1); rv.addWidget(self.chk_heatmap); R.addLayout(rv)

        h=QHBoxLayout(self); h.addWidget(left,1); h.addWidget(right,1)

        # wiring
        MANAGER.data_changed.connect(self._refresh)
        self.col_search.textChanged.connect(self._filter_cols)
        self.btn_select_all.clicked.connect(lambda: self._select_all(True))
        self.btn_clear.clicked.connect(lambda: self._select_all(False))
        self.btn_apply_view.clicked.connect(self._apply_view)
        self.btn_commit_cols.clicked.connect(self._commit_cols)
        self.btn_commit_rows.clicked.connect(self._commit_rows)
        self.btn_save_new.clicked.connect(self._save_new)
        self.btn_run.clicked.connect(self._run_cmd)
        self.btn_scatter.clicked.connect(self._scatter)
        self.btn_bar.clicked.connect(self._bar)
        self.btn_heatmap.clicked.connect(self._heatmap)
        self.chk_heatmap.stateChanged.connect(lambda s: MANAGER.set_heatmap(s==Qt.Checked))

    def _refresh(self, df: pd.DataFrame):
        self.col_list.clear()
        if df is None or df.empty: return
        for c in df.columns:
            it=QListWidgetItem(c); it.setFlags(it.flags()|Qt.ItemIsUserCheckable); it.setCheckState(Qt.Unchecked)
            self.col_list.addItem(it)
        self.topn_col.clear(); self.topn_col.addItems(["(none)"] + df.select_dtypes(include="number").columns.astype(str).tolist())
        toks = list(df.columns.astype(str).tolist()) + ["abs(", "mean(", "median(", "std(", "min(", "max(", "clip(", "round(", "sqrt("]
        self.completer.setModel(QStringListModel(toks))

    def _filter_cols(self, t:str):
        t=(t or "").strip().lower()
        for i in range(self.col_list.count()):
            it=self.col_list.item(i); it.setHidden(t not in it.text().lower())

    def _selected_cols(self): return [self.col_list.item(i).text() for i in range(self.col_list.count()) if self.col_list.item(i).checkState()==Qt.Checked]
    def _select_all(self, on:bool):
        st=Qt.Checked if on else Qt.Unchecked
        for i in range(self.col_list.count()): self.col_list.item(i).setCheckState(st)
    def _apply_view(self):
        df=MANAGER.df
        if df is None or df.empty: return
        cols=self._selected_cols(); out=df.copy()
        if self.chk_show_only.isChecked() and cols: out=out[cols]
        MANAGER.data_changed.emit(out)
    def _commit_cols(self):
        df=MANAGER.df
        if df is None or df.empty: return
        cols=self._selected_cols()
        if not cols: QMessageBox.information(self,"No selection","Select columns to commit."); return
        MANAGER.df = df[cols].copy()
    def _commit_rows(self):
        df=MANAGER.df
        if df is None or df.empty: return
        s=max(1,int(self.row_start.value())); e=max(s,int(self.row_end.value()))
        out=df.iloc[s-1:e].copy()
        col=self.topn_col.currentText()
        if col and col!="(none)" and col in out.columns:
            try: out=out.nlargest(int(self.topn_n.value()), col)
            except Exception: pass
        MANAGER.df=out
    def _save_new(self):
        df=MANAGER.df
        if df is None or df.empty: return
        label, ok = QInputDialog.getText(self, "Save as New Dataset", "Name label:", text="dataset")
        if not ok or not label.strip(): return
        path=save_snapshot(df, label.strip()); QMessageBox.information(self,"Saved",f"Snapshot written to:\n{path}")
    def _run_cmd(self):
        df=MANAGER.df
        if df is None or df.empty: return
        out,msg=apply_command(df, self.cmd.text().strip()); MANAGER.df=out
        MANAGER.summary_changed.emit(f"{MANAGER._make_summary(out)}\n\nLast command: {self.cmd.text().strip()}\n{msg}")
    def _scatter(self):
        df=MANAGER.df
        if df is None or df.empty: return
        num=df.select_dtypes(include="number").columns.tolist()
        if len(num)<2: return
        popup_scatter(df, num[0], num[1], parent=self, title="Scatter")
    def _bar(self):
        df=MANAGER.df
        if df is None or df.empty: return
        num=df.select_dtypes(include="number").columns.tolist()
        if not num: return
        label=next((c for c in df.columns if c not in num), df.columns[0])
        popup_bar(df, label, num[0], parent=self, title="Bar")
    def _heatmap(self):
        if not MANAGER.heatmap_on(): return
        df=MANAGER.df.select_dtypes(include="number")
        if df.empty: return
        popup_heatmap(df, parent=self, title="Correlation Heatmap")

# ======================================================================================
# Mid action strip (your red area)
# ======================================================================================
class MidActionStrip(QWidget):
    """Sits between main table and bottom tools: left=load controls, right=promote buttons."""
    def __init__(self, parent_window):
        super().__init__()
        self.parent_window = parent_window
        self.setObjectName("MidStrip")
        left = QHBoxLayout()
        self.btn_open_csv = QPushButton("Open CSV…")
        self.btn_open_folder = QPushButton("Load Folder…")
        left.addWidget(self.btn_open_csv); left.addWidget(self.btn_open_folder); left.addStretch(1)

        right = QHBoxLayout()
        self.btn_prom_explorer = QPushButton("Promote → Explorer")
        self.btn_prom_goals    = QPushButton("Promote → Goals (Motive)")
        self.btn_prom_gov      = QPushButton("Promote → Governed View")
        self.btn_prom_arch     = QPushButton("Promote → Archive")
        [right.addWidget(b) for b in (self.btn_prom_explorer, self.btn_prom_goals, self.btn_prom_gov, self.btn_prom_arch)]
        right.addStretch(1)

        h = QHBoxLayout(self)
        h.setContentsMargins(0,0,0,0)
        h.addLayout(left,1); h.addLayout(right,1)

        # wire
        self.btn_open_csv.clicked.connect(parent_window._open_csv)
        self.btn_open_folder.clicked.connect(parent_window._open_folder)
        self.btn_prom_explorer.clicked.connect(lambda: parent_window._goto(2))
        self.btn_prom_goals.clicked.connect(lambda: parent_window._goto(4))
        self.btn_prom_gov.clicked.connect(parent_window._promote_governed)
        self.btn_prom_arch.clicked.connect(parent_window._promote_archive)

# ======================================================================================
# Main Window
# ======================================================================================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DataCanvas – Constant GUI Frame (v01.02)")
        self.setMinimumSize(1400, 900)

        # Toolbar (kept minimal now; main actions moved to mid strip)
        tb=QToolBar("TopNav"); tb.setIconSize(QSize(18,18)); self.addToolBar(tb)
        self.act_pan = tb.addAction("Jump to Panoramic View (Explorer)")
        self.act_bkt = tb.addAction("Jump to (Buckets)")
        self.act_goal= tb.addAction("Jump to Goals (Motive)")
        self.act_view= tb.addAction("Jump to curated views")
        self.act_arch= tb.addAction("Jump to Archiver")
        self.act_logs= tb.addAction("Jump to View Logs")
        self.act_charts = tb.addAction("Run Intel on data / draw charts")

        # Left menu
        self.left = QListWidget()
        for name in ["1. Home","2. Staging","3. Explorer","4. Buckets","5. Goals","6. Views","7. Archives","8. Logs","9. Charts"]:
            self.left.addItem(name)
        self.left.setFixedWidth(160); self.left.setCurrentRow(2)

        # Center + mid strip + bottom tools
        self.main_view = MainDataArea()
        self.mid_strip = MidActionStrip(self)  # <-- new
        self.right_panel = RightInsightsPanel(); self.right_panel.setFixedWidth(340)
        self.bottom = BottomTools()

        # Splitters
        spl = QSplitter(Qt.Horizontal)
        spl.addWidget(self.left)
        mid = QSplitter(Qt.Horizontal)
        center = QWidget()
        cbox=QVBoxLayout(center); cbox.setContentsMargins(8,8,8,8)
        cbox.addWidget(self.main_view,1)
        cbox.addWidget(self.mid_strip, 0)   # <-- lives in your red band
        cbox.addWidget(self.bottom,0)
        mid.addWidget(center); mid.addWidget(self.right_panel)
        mid.setStretchFactor(0,1); mid.setStretchFactor(1,0)
        spl.addWidget(mid); spl.setStretchFactor(0,0); spl.setStretchFactor(1,1)
        central=QWidget(); v=QVBoxLayout(central); v.addWidget(spl,1); self.setCentralWidget(central)

        # Navigation
        self.act_pan.triggered.connect(lambda: self._goto(2))
        self.act_bkt.triggered.connect(lambda: self._goto(3))
        self.act_goal.triggered.connect(lambda: self._goto(4))
        self.act_view.triggered.connect(lambda: self._goto(5))
        self.act_arch.triggered.connect(lambda: self._goto(6))
        self.act_logs.triggered.connect(lambda: self._goto(7))
        self.act_charts.triggered.connect(self.bottom._heatmap)
        self.left.currentRowChanged.connect(self._menu_changed)

        MANAGER.summary_changed.emit("No data loaded.\nOpen a CSV or folder to start.")

    # ---- file loaders
    def _open_csv(self):
        path,_=QFileDialog.getOpenFileName(self,"Open CSV","","CSV Files (*.csv)")
        if not path: return
        try:
            df=pd.read_csv(path, low_memory=False, dtype=str)
            for c in df.columns:
                s=df[c].astype(str).str.replace(",","",regex=False)
                num=pd.to_numeric(s, errors="coerce")
                if num.notna().mean()>0.7: df[c]=num
            MANAGER.df=df; MANAGER.set_lineage(source=os.path.basename(path))
        except Exception as e:
            QMessageBox.critical(self,"Load Error",str(e))

    def _open_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Load Folder with CSVs")
        if not folder: return
        csvs = [os.path.join(folder,f) for f in os.listdir(folder) if f.lower().endswith(".csv")]
        if not csvs:
            QMessageBox.information(self,"No CSVs","No CSV files found in the selected folder."); return
        frames=[]; sources=[]
        try:
            # union columns outer-join style by concat
            for p in csvs:
                df=pd.read_csv(p, low_memory=False, dtype=str)
                # light numeric coercion per column
                for c in df.columns:
                    s=df[c].astype(str).str.replace(",","",regex=False)
                    num=pd.to_numeric(s, errors="coerce")
                    if num.notna().mean()>0.7: df[c]=num
                frames.append(df); sources.append(os.path.basename(p))
            if not frames: return
            # Align columns with outer concat
            all_df = pd.concat(frames, ignore_index=True, sort=False)
            MANAGER.df = all_df
            MANAGER.set_lineage(source="; ".join(sources[:6]) + (" …" if len(sources)>6 else ""))
            QMessageBox.information(self,"Loaded",f"Loaded {len(csvs)} CSV files.\nRows: {len(all_df):,}  Cols: {len(all_df.columns)}")
        except Exception as e:
            QMessageBox.critical(self,"Folder Load Error",str(e))

    # ---- promotions & nav
    def _goto(self, idx: int): self.left.setCurrentRow(idx)
    def _menu_changed(self, idx: int):
        labels = ["Home","Staging","Explorer","Buckets","Goals","Views","Archives","Logs","Charts"]
        MANAGER.set_section(labels[idx] if 0<=idx<len(labels) else "Unknown")

    def _promote_governed(self):
        df=MANAGER.df
        if df is None or df.empty:
            QMessageBox.information(self,"No data","Nothing to export."); return
        purpose, ok = QInputDialog.getText(self,"Governed View","Purpose statement (>=10 chars):")
        if not ok: return
        try:
            view_dir=export_governed_csv(df, purpose, MANAGER.lineage())
            QMessageBox.information(self,"Exported",f"Governed view created:\n{view_dir}")
            self._goto(6)
        except Exception as e:
            QMessageBox.critical(self,"Export Error",str(e))

    def _promote_archive(self):
        try:
            z=archive_governed()
            QMessageBox.information(self,"Archived",f"Project archived:\n{z}")
            self._goto(6)
        except Exception as e:
            QMessageBox.critical(self,"Archive Error",str(e))

# ======================================================================================
def main():
    app=QApplication(sys.argv)
    w=MainWindow(); w.show()
    sys.exit(app.exec())

if __name__=="__main__":
    main()