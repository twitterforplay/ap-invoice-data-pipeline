from __future__ import annotations

from html import escape
from typing import Any

import pandas as pd
import plotly.express as px
import psycopg
import streamlit as st
from psycopg.rows import dict_row

from src.config import Settings

_PLOT_CONFIG = {"displayModeBar": False}

_CUSTOM_CSS = """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
        color: #0F172A;
    }
    code, pre {
        font-family: 'JetBrains Mono', monospace;
    }
    .block-container {
        padding-top: 1.1rem;
        padding-bottom: 2.2rem;
        max-width: 1480px;
    }
    [data-testid="stSidebar"] {
        background-color: #FFFFFF;
        border-right: 1px solid #CBD5E1;
    }
    [data-testid="stSidebar"] .block-container {
        padding-top: 1.5rem;
    }
    .page-header {
        display: flex;
        justify-content: space-between;
        align-items: baseline;
        border-bottom: 2px solid #CBD5E1;
        padding-bottom: 0.7rem;
        margin-bottom: 1rem;
    }
    .page-title {
        font-size: 1.85rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        color: #0F172A;
        margin: 0;
    }
    .page-meta {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.92rem;
        font-weight: 500;
        color: #1E293B;
    }
    .status-bar {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 12px 16px;
        border-radius: 8px;
        font-size: 0.98rem;
        font-weight: 600;
        margin-bottom: 1.1rem;
    }
    .status-breach {
        background: #FEE2E2;
        border: 1px solid #FCA5A5;
        color: #7F1D1D;
    }
    .status-ok {
        background: #DCFCE7;
        border: 1px solid #86EFAC;
        color: #14532D;
    }
    .status-dot {
        width: 10px;
        height: 10px;
        border-radius: 50%;
        display: inline-block;
        flex-shrink: 0;
    }
    .dot-red { background: #DC2626; }
    .dot-green { background: #16A34A; }
    .kpi-card {
        background: #FFFFFF;
        border: 1px solid #CBD5E1;
        border-radius: 8px;
        padding: 16px 18px;
        height: 100%;
    }
    .kpi-label {
        font-size: 0.85rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: #334155;
        margin-bottom: 8px;
    }
    .kpi-value {
        font-size: 1.95rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        color: #0F172A;
        font-variant-numeric: tabular-nums;
        line-height: 1.15;
    }
    .kpi-sub {
        font-size: 0.92rem;
        font-weight: 500;
        color: #334155;
        margin-top: 6px;
        font-variant-numeric: tabular-nums;
    }
    .kpi-accent-red { border-top: 3px solid #DC2626; }
    .kpi-accent-green { border-top: 3px solid #15803D; }
    .kpi-accent-navy { border-top: 3px solid #1E3A5F; }
    .section-title {
        font-size: 1.08rem;
        font-weight: 700;
        color: #0F172A;
        margin: 0 0 0.7rem 0;
    }
    .sidebar-section {
        font-size: 0.82rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: #334155;
        margin: 0.25rem 0 0.5rem 0;
    }
    .policy-table {
        width: 100%;
        border-collapse: collapse;
        font-size: 0.88rem;
    }
    .policy-table td {
        padding: 5px 0;
        border-bottom: 1px solid #E2E8F0;
        color: #334155;
        font-weight: 500;
    }
    .policy-table td:last-child {
        text-align: right;
        font-family: 'JetBrains Mono', monospace;
        color: #0F172A;
        font-weight: 600;
    }
    .footnote {
        font-size: 0.88rem;
        color: #334155;
        margin-top: 0.6rem;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 24px;
        border-bottom: 2px solid #E2E8F0;
    }
    .stTabs [data-baseweb="tab"] {
        font-size: 1rem;
        font-weight: 600;
        color: #334155;
        padding-bottom: 10px;
    }
    .stTabs [aria-selected="true"] {
        color: #0F172A !important;
    }
</style>
"""


def _kpi_card(label: str, value: str, sub: str, accent: str = "") -> str:
    accent_cls = f" {accent}" if accent else ""
    return (
        f"<div class='kpi-card{accent_cls}'>"
        f"<div class='kpi-label'>{escape(label)}</div>"
        f"<div class='kpi-value'>{escape(value)}</div>"
        f"<div class='kpi-sub'>{escape(sub)}</div>"
        f"</div>"
    )


def _style_chart(fig: Any, height: int = 360) -> Any:
    fig.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", size=14, color="#0F172A"),
        height=height,
        margin=dict(l=10, r=34, t=24, b=28),
    )
    fig.update_traces(textfont=dict(size=14, color="#0F172A"))
    fig.update_xaxes(
        showgrid=True,
        gridcolor="#E2E8F0",
        zeroline=True,
        zerolinecolor="#94A3B8",
        tickfont=dict(size=13, color="#0F172A"),
        title_font=dict(size=14, color="#1E293B"),
    )
    fig.update_yaxes(
        showgrid=False,
        tickfont=dict(size=13, color="#0F172A"),
        title_font=dict(size=14, color="#1E293B"),
    )
    return fig


@st.cache_data(ttl=15)
def fetch_runs_summary(conninfo: str) -> list[dict[str, Any]]:
    with (
        psycopg.connect(conninfo, autocommit=True) as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        cur.execute(
            """
            SELECT
                run_id::text AS run_id,
                started_at,
                finished_at,
                status,
                total_files,
                processed_count,
                quarantined_count,
                duplicate_count,
                COALESCE(duration_ms, 0) AS duration_ms,
                COALESCE(error_rate_pct, 0.00) AS error_rate_pct,
                sla_breached,
                sla_reason
            FROM pipeline_runs
            ORDER BY started_at DESC;
            """
        )
        return list(cur.fetchall())


@st.cache_data(ttl=15)
def load_dashboard_data(conninfo: str, selected_run_id: str | None) -> dict[str, Any]:
    """Loads all dashboard datasets over a single PostgreSQL connection."""
    run_filter_sql = "WHERE run_id = %s" if selected_run_id else ""
    run_filter_and = "AND q.run_id = %s" if selected_run_id else ""
    clean_filter_and = "AND c.run_id = %s" if selected_run_id else ""
    params: tuple[Any, ...] = (selected_run_id,) if selected_run_id else ()

    with (
        psycopg.connect(conninfo, autocommit=True) as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        cur.execute(
            f"""
            SELECT
                q.error_id,
                q.run_id::text AS run_id,
                q.file_name,
                COALESCE(q.file_type, 'unknown') AS file_type,
                q.error_code,
                q.error_detail,
                q.reported_total,
                COALESCE(q.reported_currency, 'THB') AS reported_currency,
                q.raw_payload,
                q.is_resolved,
                q.created_at
            FROM quarantine_errors q
            WHERE 1=1 {run_filter_and}
            ORDER BY q.created_at DESC, q.error_id DESC;
            """,
            params,
        )
        quarantine_rows = list(cur.fetchall())

        cur.execute(
            f"""
            SELECT
                primary_error_code AS error_code,
                SUM(doc_exposure) AS exposure_thb,
                COUNT(*) AS document_count
            FROM (
                SELECT DISTINCT ON (q.run_id, q.file_name)
                    q.error_code AS primary_error_code,
                    ABS(q.reported_total) AS doc_exposure
                FROM quarantine_errors q
                WHERE q.reported_total IS NOT NULL
                  AND COALESCE(q.reported_currency, 'THB') = 'THB'
                  AND q.error_code <> 'DUPLICATE_FILE'
                  {run_filter_and}
                ORDER BY q.run_id, q.file_name, q.error_id
            ) deduped
            GROUP BY primary_error_code
            ORDER BY exposure_thb DESC;
            """,
            params,
        )
        exposure_by_code = list(cur.fetchall())

        cur.execute(
            f"""
            SELECT
                c.invoice_pk,
                c.run_id::text AS run_id,
                c.vendor_id,
                v.vendor_name,
                v.tax_id,
                c.invoice_number,
                c.invoice_date,
                c.due_date,
                c.currency,
                c.subtotal,
                c.vat_amount,
                c.total_amount,
                c.created_at
            FROM clean_invoices c
            JOIN vendor_master v ON v.vendor_id = c.vendor_id
            WHERE 1=1 {clean_filter_and}
            ORDER BY c.invoice_date DESC, c.invoice_pk DESC;
            """,
            params,
        )
        clean_rows = list(cur.fetchall())

        cur.execute(
            f"""
            SELECT file_type, outcome, COUNT(*) AS doc_count
            FROM (
                SELECT file_type, processing_status AS outcome
                FROM raw_documents
                {run_filter_sql}
                UNION ALL
                SELECT COALESCE(q.file_type, 'unknown') AS file_type,
                       CASE
                           WHEN q.error_code = 'DUPLICATE_FILE' THEN 'DUPLICATE'
                           ELSE 'QUARANTINED'
                       END AS outcome
                FROM quarantine_errors q
                WHERE (q.file_hash IS NULL OR q.error_code = 'DUPLICATE_FILE')
                  {run_filter_and}
            ) combined
            GROUP BY file_type, outcome
            ORDER BY file_type, outcome;
            """,
            params + params if selected_run_id else (),
        )
        format_outcomes = list(cur.fetchall())

    return {
        "quarantine": quarantine_rows,
        "exposure_by_code": exposure_by_code,
        "clean_invoices": clean_rows,
        "format_outcomes": format_outcomes,
    }


def render_dashboard() -> None:
    st.set_page_config(page_title="AP Invoice Operations", layout="wide")
    st.markdown(_CUSTOM_CSS, unsafe_allow_html=True)

    settings = Settings.from_env()

    try:
        all_runs = fetch_runs_summary(settings.conninfo)
    except Exception as exc:
        host_port = f"{settings.postgres_host}:{settings.postgres_port}"
        st.error(f"Database connection failed ({host_port}).")
        st.code(str(exc))
        return

    if not all_runs:
        st.info("No pipeline runs found in PostgreSQL.")
        return

    with st.sidebar:
        st.markdown("<div class='sidebar-section'>Batch Scope</div>", unsafe_allow_html=True)
        run_options: dict[str, str | None] = {}
        for idx, r in enumerate(all_runs):
            tag = "Latest" if idx == 0 else f"Run {len(all_runs) - idx}"
            label = f"{tag} · {r['run_id'][:8]} ({r['processed_count']}/{r['total_files']})"
            run_options[label] = r["run_id"]
        run_options["All Runs (Aggregated)"] = None

        selected_label = st.selectbox(
            "Batch",
            options=list(run_options.keys()),
            index=0,
            label_visibility="collapsed",
        )
        selected_run_id = run_options[selected_label]

        st.divider()
        st.markdown("<div class='sidebar-section'>Manual Benchmark</div>", unsafe_allow_html=True)
        manual_mins_per_doc = st.slider(
            "Minutes per invoice (manual ERP)",
            min_value=1.0,
            max_value=15.0,
            value=5.0,
            step=0.5,
        )

        st.divider()
        st.markdown("<div class='sidebar-section'>Validation Policy</div>", unsafe_allow_html=True)
        max_mb = settings.max_file_size_bytes // (1024 * 1024)
        st.markdown(
            f"""
            <table class='policy-table'>
                <tr><td>VAT Rate</td><td>{float(settings.default_vat_rate) * 100:.2f}%</td></tr>
                <tr><td>Rounding Tol.</td><td>±{settings.rounding_tolerance:.2f} THB</td></tr>
                <tr><td>Max File Size</td><td>{max_mb} MB</td></tr>
                <tr><td>Error SLA</td><td>&le; {settings.sla_max_error_rate_pct:.1f}%</td></tr>
                <tr><td>Latency SLA</td><td>&le; {settings.sla_max_ms_per_file} ms</td></tr>
            </table>
            """,
            unsafe_allow_html=True,
        )
        st.write("")
        if st.button("Refresh", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

    data = load_dashboard_data(settings.conninfo, selected_run_id)
    runs_df = pd.DataFrame(all_runs)
    scoped_runs = runs_df[runs_df["run_id"] == selected_run_id] if selected_run_id else runs_df

    total_files = int(scoped_runs["total_files"].sum())
    processed_count = int(scoped_runs["processed_count"].sum())
    quarantined_count = int(scoped_runs["quarantined_count"].sum())
    duplicate_count = int(scoped_runs["duplicate_count"].sum())
    duration_ms = int(scoped_runs["duration_ms"].sum())

    pass_rate = (processed_count / total_files * 100.0) if total_files else 0.0
    quar_rate = (quarantined_count / total_files * 100.0) if total_files else 0.0
    dup_rate = (duplicate_count / total_files * 100.0) if total_files else 0.0
    avg_latency_ms = (duration_ms / total_files) if total_files else 0.0

    banner_run = scoped_runs.iloc[0]
    run_short = str(banner_run["run_id"])[:8]

    st.markdown(
        f"<div class='page-header'>"
        f"<h1 class='page-title'>AP Invoice Operations</h1>"
        f"<span class='page-meta'>DB: {escape(settings.postgres_db)} · "
        f"Run: {escape(run_short)} · Currency: THB</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    if bool(banner_run["sla_breached"]):
        st.markdown(
            f"<div class='status-bar status-breach'>"
            f"<span class='status-dot dot-red'></span>"
            f"<span><strong>SLA Breach</strong> — {escape(str(banner_run['sla_reason']))}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"<div class='status-bar status-ok'>"
            f"<span class='status-dot dot-green'></span>"
            f"<span><strong>SLA Within Threshold</strong> — "
            f"Quarantine {quar_rate:.2f}% (limit {settings.sla_max_error_rate_pct:.1f}%) · "
            f"Avg {avg_latency_ms:.1f} ms/doc</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

    tab_de, tab_dx = st.tabs(["Ingestion & Quality", "Financial Impact"])

    with tab_de:
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.markdown(
            _kpi_card("Documents", f"{total_files:,}", "scanned in scope"),
            unsafe_allow_html=True,
        )
        c2.markdown(
            _kpi_card(
                "Accepted",
                f"{pass_rate:.2f}%",
                f"{processed_count:,} posted to ledger",
                "kpi-accent-green",
            ),
            unsafe_allow_html=True,
        )
        c3.markdown(
            _kpi_card(
                "Quarantined",
                f"{quar_rate:.2f}%",
                f"{quarantined_count:,} blocked by rules",
                "kpi-accent-red" if bool(banner_run["sla_breached"]) else "",
            ),
            unsafe_allow_html=True,
        )
        c4.markdown(
            _kpi_card("Duplicates", f"{dup_rate:.2f}%", f"{duplicate_count:,} exact hash skips"),
            unsafe_allow_html=True,
        )
        c5.markdown(
            _kpi_card("Avg Latency", f"{avg_latency_ms:.1f} ms", f"{duration_ms:,} ms batch total"),
            unsafe_allow_html=True,
        )

        st.write("")
        quar_df = pd.DataFrame(data["quarantine"])
        col_left, col_right = st.columns(2)

        with col_left, st.container(border=True):
            st.markdown(
                "<div class='section-title'>Rejection Reasons</div>", unsafe_allow_html=True
            )
            if not quar_df.empty:
                code_counts = (
                    quar_df.groupby("error_code", as_index=False)
                    .size()
                    .rename(columns={"size": "occurrences"})
                    .sort_values("occurrences", ascending=True)
                )
                fig_codes = px.bar(
                    code_counts,
                    x="occurrences",
                    y="error_code",
                    orientation="h",
                    text="occurrences",
                    color_discrete_sequence=["#B91C1C"],
                )
                fig_codes.update_traces(
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate="%{y}: %{x} occurrences<extra></extra>",
                )
                _style_chart(fig_codes, height=360)
                fig_codes.update_layout(
                    showlegend=False,
                    yaxis_title="",
                    xaxis_title="Occurrences",
                    xaxis=dict(dtick=1),
                )
                st.plotly_chart(fig_codes, use_container_width=True, config=_PLOT_CONFIG)
            else:
                st.info("No rejected records in this scope.")

        with col_right, st.container(border=True):
            st.markdown("<div class='section-title'>Volume by Format</div>", unsafe_allow_html=True)
            fmt_df = pd.DataFrame(data["format_outcomes"])
            if not fmt_df.empty:
                fig_fmt = px.bar(
                    fmt_df,
                    x="file_type",
                    y="doc_count",
                    color="outcome",
                    barmode="group",
                    text="doc_count",
                    color_discrete_map={
                        "PROCESSED": "#15803D",
                        "QUARANTINED": "#B91C1C",
                        "DUPLICATE": "#B45309",
                    },
                )
                fig_fmt.update_traces(
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate="%{x} · %{fullData.name}: %{y}<extra></extra>",
                )
                _style_chart(fig_fmt, height=360)
                fig_fmt.update_layout(
                    xaxis_title="Format",
                    yaxis_title="Documents",
                    legend_title="",
                    legend=dict(
                        orientation="h",
                        yanchor="bottom",
                        y=1.02,
                        xanchor="right",
                        x=1,
                        font=dict(size=13, color="#0F172A"),
                    ),
                )
                st.plotly_chart(fig_fmt, use_container_width=True, config=_PLOT_CONFIG)
            else:
                st.info("No format data available.")

        st.write("")
        with st.container(border=True):
            st.markdown("<div class='section-title'>Quarantine Queue</div>", unsafe_allow_html=True)
            if not quar_df.empty:
                f1, f2 = st.columns(2)
                code_choices = ["All Rules"] + sorted(quar_df["error_code"].unique().tolist())
                type_choices = ["All Formats"] + sorted(quar_df["file_type"].unique().tolist())
                picked_code = f1.selectbox("Rule", code_choices)
                picked_type = f2.selectbox("Format", type_choices)

                filtered_q = quar_df.copy()
                if picked_code != "All Rules":
                    filtered_q = filtered_q[filtered_q["error_code"] == picked_code]
                if picked_type != "All Formats":
                    filtered_q = filtered_q[filtered_q["file_type"] == picked_type]

                q_view = filtered_q[
                    [
                        "file_name",
                        "file_type",
                        "error_code",
                        "error_detail",
                        "reported_total",
                        "is_resolved",
                        "created_at",
                    ]
                ]
                st.dataframe(
                    q_view,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "file_name": st.column_config.TextColumn("File", width="medium"),
                        "file_type": st.column_config.TextColumn("Type", width="small"),
                        "error_code": st.column_config.TextColumn("Rule", width="medium"),
                        "error_detail": st.column_config.TextColumn("Detail", width="large"),
                        "reported_total": st.column_config.NumberColumn(
                            "Amount (THB)", format="฿%.2f", width="small"
                        ),
                        "is_resolved": st.column_config.CheckboxColumn("Done", width="small"),
                        "created_at": st.column_config.DatetimeColumn(
                            "Timestamp", format="YYYY-MM-DD HH:mm", width="medium"
                        ),
                    },
                )

                with st.expander("Raw Payload (JSONB)"):
                    candidates = filtered_q[filtered_q["raw_payload"].notna()]
                    if not candidates.empty:
                        picked = st.selectbox(
                            "Document",
                            options=candidates["file_name"].unique().tolist(),
                        )
                        row = candidates[candidates["file_name"] == picked].iloc[0]
                        st.json(row["raw_payload"])
                    else:
                        st.caption("No structured payload captured for the selected errors.")
            else:
                st.info("Quarantine queue is empty.")

        st.write("")
        with st.container(border=True):
            st.markdown("<div class='section-title'>Run Log</div>", unsafe_allow_html=True)
            st.dataframe(
                runs_df[
                    [
                        "run_id",
                        "started_at",
                        "status",
                        "total_files",
                        "processed_count",
                        "quarantined_count",
                        "duplicate_count",
                        "duration_ms",
                        "error_rate_pct",
                        "sla_breached",
                    ]
                ],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "run_id": st.column_config.TextColumn("Run ID"),
                    "started_at": st.column_config.DatetimeColumn(
                        "Started", format="YYYY-MM-DD HH:mm:ss"
                    ),
                    "status": st.column_config.TextColumn("Status", width="small"),
                    "total_files": st.column_config.NumberColumn("Total"),
                    "processed_count": st.column_config.NumberColumn("Accepted"),
                    "quarantined_count": st.column_config.NumberColumn("Quarantined"),
                    "duplicate_count": st.column_config.NumberColumn("Duplicates"),
                    "duration_ms": st.column_config.NumberColumn("Duration (ms)"),
                    "error_rate_pct": st.column_config.NumberColumn("Error %", format="%.2f%%"),
                    "sla_breached": st.column_config.CheckboxColumn("SLA Breach"),
                },
            )

    with tab_dx:
        clean_df = pd.DataFrame(data["clean_invoices"])
        exp_code_df = pd.DataFrame(data["exposure_by_code"])

        approved_thb = (
            float(clean_df.loc[clean_df["currency"] == "THB", "total_amount"].astype(float).sum())
            if not clean_df.empty
            else 0.0
        )
        if not exp_code_df.empty:
            exp_code_df["exposure_thb"] = exp_code_df["exposure_thb"].astype(float)
            prevented_thb = float(exp_code_df["exposure_thb"].sum())
            exposed_docs = int(exp_code_df["document_count"].sum())
        else:
            prevented_thb = 0.0
            exposed_docs = 0

        manual_total_sec = total_files * manual_mins_per_doc * 60.0
        pipeline_total_sec = duration_ms / 1000.0
        saved_minutes = max(0.0, (manual_total_sec - pipeline_total_sec) / 60.0)
        cycle_reduction_pct = (
            ((manual_total_sec - pipeline_total_sec) / manual_total_sec * 100.0)
            if manual_total_sec > 0
            else 0.0
        )

        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(
            _kpi_card(
                "Approved AP Spend",
                f"฿{approved_thb:,.2f}",
                f"{processed_count:,} verified invoices",
                "kpi-accent-navy",
            ),
            unsafe_allow_html=True,
        )
        k2.markdown(
            _kpi_card(
                "Blocked Exposure",
                f"฿{prevented_thb:,.2f}",
                f"{exposed_docs:,} risky docs (deduplicated)",
                "kpi-accent-red",
            ),
            unsafe_allow_html=True,
        )
        k3.markdown(
            _kpi_card(
                "Est. Time Saved*",
                f"{saved_minutes:,.1f} min",
                f"{saved_minutes / 60.0:.2f} hrs @ {manual_mins_per_doc:.1f} min/doc",
            ),
            unsafe_allow_html=True,
        )
        k4.markdown(
            _kpi_card(
                "Cycle Reduction*",
                f"{cycle_reduction_pct:.2f}%",
                f"{pipeline_total_sec:.2f}s automated vs {manual_total_sec / 60.0:.0f}m manual",
                "kpi-accent-green",
            ),
            unsafe_allow_html=True,
        )
        st.markdown(
            "<div class='footnote'>*Time saved and cycle reduction are simulated against the "
            "sidebar manual baseline. Monetary totals are queried directly from PostgreSQL "
            "(<code>NUMERIC(14,2)</code>) with document-level deduplication.</div>",
            unsafe_allow_html=True,
        )

        st.write("")
        b_left, b_right = st.columns(2)
        with b_left, st.container(border=True):
            st.markdown(
                "<div class='section-title'>Blocked Exposure by Rule (THB)</div>",
                unsafe_allow_html=True,
            )
            if not exp_code_df.empty:
                fig_exp = px.bar(
                    exp_code_df,
                    x="error_code",
                    y="exposure_thb",
                    color_discrete_sequence=["#B45309"],
                    text_auto=",.0f",
                )
                fig_exp.update_traces(
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate="%{x}: ฿%{y:,.2f}<extra></extra>",
                )
                _style_chart(fig_exp, height=360)
                fig_exp.update_layout(
                    showlegend=False,
                    xaxis_title="Rule",
                    yaxis_title="THB",
                )
                st.plotly_chart(fig_exp, use_container_width=True, config=_PLOT_CONFIG)
            else:
                st.info("No blocked monetary exposure in this scope.")

        with b_right, st.container(border=True):
            st.markdown(
                "<div class='section-title'>Approved Spend by Vendor (THB)</div>",
                unsafe_allow_html=True,
            )
            if not clean_df.empty:
                clean_thb = clean_df[clean_df["currency"] == "THB"].copy()
                clean_thb["total_amount"] = clean_thb["total_amount"].astype(float)
                vendor_spend = (
                    clean_thb.groupby("vendor_name", as_index=False)["total_amount"]
                    .sum()
                    .sort_values("total_amount", ascending=True)
                )
                fig_vendor = px.bar(
                    vendor_spend,
                    x="total_amount",
                    y="vendor_name",
                    orientation="h",
                    color_discrete_sequence=["#1E3A5F"],
                    text_auto=",.0f",
                )
                fig_vendor.update_traces(
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate="%{y}: ฿%{x:,.2f}<extra></extra>",
                )
                _style_chart(fig_vendor, height=360)
                fig_vendor.update_layout(xaxis_title="THB", yaxis_title="")
                st.plotly_chart(fig_vendor, use_container_width=True, config=_PLOT_CONFIG)
            else:
                st.info("No verified invoices in this scope.")

        st.write("")
        with st.container(border=True):
            st.markdown(
                "<div class='section-title'>Approved Invoices</div>",
                unsafe_allow_html=True,
            )
            if not clean_df.empty:
                c_view = clean_df[
                    [
                        "invoice_number",
                        "vendor_id",
                        "vendor_name",
                        "invoice_date",
                        "due_date",
                        "subtotal",
                        "vat_amount",
                        "total_amount",
                        "currency",
                    ]
                ]
                st.dataframe(
                    c_view,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "invoice_number": st.column_config.TextColumn("Invoice No."),
                        "vendor_id": st.column_config.TextColumn("Vendor ID", width="small"),
                        "vendor_name": st.column_config.TextColumn("Vendor"),
                        "invoice_date": st.column_config.DateColumn("Invoice Date"),
                        "due_date": st.column_config.DateColumn("Due Date"),
                        "subtotal": st.column_config.NumberColumn("Subtotal", format="฿%.2f"),
                        "vat_amount": st.column_config.NumberColumn("VAT", format="฿%.2f"),
                        "total_amount": st.column_config.NumberColumn("Total", format="฿%.2f"),
                        "currency": st.column_config.TextColumn("CCY", width="small"),
                    },
                )
            else:
                st.info("No rows in clean_invoices for this scope.")


if __name__ == "__main__":
    render_dashboard()
