import base64
from datetime import timedelta
from html import escape
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

from database import (
    clear_all_records,
    create_connection,
    create_table,
    delete_records_by_date,
    normalize_coin_names,
)
from fetch_data import fetch_market_data, load_coin_config, save_coin_config, save_market_data

try:
    import plotly.express as px
    import plotly.graph_objects as go

    HAS_PLOTLY = True
except ModuleNotFoundError:
    HAS_PLOTLY = False


DATE_FILTER_PROMPT = "Select date filter"
CHART_TEMPLATE = "plotly_dark"
FALLBACK_USD_TO_INR = 83.5
CURRENCY_OPTIONS = {
    "USD": {
        "label": "USD ($)",
        "symbol": "$",
        "price_column": "price_usd",
        "volume_column": "volume_usd",
        "number_format": "$%.2f",
    },
    "INR": {
        "label": "INR (₹)",
        "symbol": "₹",
        "price_column": "price_inr",
        "volume_column": "volume_inr",
        "number_format": "₹%.2f",
    },
}
LOGO_PATH = Path("logo.png")


st.set_page_config(
    page_title="Cryptocurrency Market Trend Analyzer",
    page_icon=":chart_with_upwards_trend:",
    layout="wide",
    initial_sidebar_state="expanded",
)


def load_data():
    """Load clean cryptocurrency records from SQLite for the dashboard."""
    create_table()
    conn = create_connection()
    df = pd.read_sql_query("SELECT * FROM crypto_data", conn)
    conn.close()

    if df.empty:
        return df

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    for column in ["price_usd", "volume_usd", "price_inr", "volume_inr"]:
        if column not in df.columns:
            df[column] = None
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["price_usd"] = df["price_usd"].fillna(df["price"])
    df["volume_usd"] = df["volume_usd"].fillna(df["volume"])
    df["price_inr"] = df["price_inr"].fillna(df["price_usd"] * FALLBACK_USD_TO_INR)
    df["volume_inr"] = df["volume_inr"].fillna(df["volume_usd"] * FALLBACK_USD_TO_INR)
    df = df.dropna(subset=["date", "name", "price", "volume"])
    df = df[(df["price"] > 0) & (df["volume"] >= 0)]
    df = df.sort_values("date")
    return df


def load_raw_data():
    """Load all stored records for Admin Tools without removing invalid rows."""
    create_table()
    conn = create_connection()
    df = pd.read_sql_query("SELECT * FROM crypto_data", conn)
    conn.close()
    return df


def refresh_market_data():
    """Fetch fresh market data and store it in SQLite from the dashboard."""
    coins = load_coin_config()
    create_table()
    normalize_coin_names(coins)
    data = fetch_market_data(coins)
    return save_market_data(data, coins)


def get_logo_html():
    """Return the app logo image markup, falling back to text if missing."""
    if not LOGO_PATH.exists():
        return '<div class="app-logo app-logo-fallback">₿</div>'

    encoded_logo = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
    return (
        '<div class="app-logo">'
        f'<img src="data:image/png;base64,{encoded_logo}" alt="App logo">'
        "</div>"
    )


def load_live_snapshot(selected_coins, currency_code):
    """Fetch a current market snapshot for the live comparison chart."""
    coins = load_coin_config()
    coin_lookup = {coin_name: coin_id for coin_id, coin_name in coins.items()}
    currency_key = currency_code.lower()
    volume_key = f"{currency_key}_24h_vol"
    api_data = fetch_market_data(coins)
    rows = []

    for coin_name in selected_coins:
        coin_id = coin_lookup.get(coin_name)
        if not coin_id:
            continue

        coin_data = api_data.get(coin_id, {})
        live_price = coin_data.get(currency_key)
        live_volume = coin_data.get(volume_key)
        live_market_cap = coin_data.get(f"{currency_key}_market_cap")

        if live_price is None or live_volume is None:
            continue

        rows.append(
            {
                "name": coin_name,
                "live_price": live_price,
                "live_volume": live_volume,
                "live_market_cap": live_market_cap,
                "snapshot_time": pd.Timestamp.now(),
            }
        )

    return pd.DataFrame(rows)


def reset_date_filter():
    st.session_state["date_filter"] = DATE_FILTER_PROMPT
    st.session_state.pop("custom_date_range", None)


def format_refresh_interval(seconds):
    minutes = seconds // 60
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


def run_auto_refresh(enabled, interval_seconds):
    """Fetch market data on a timer while keeping dashboard selections unchanged."""
    if not enabled:
        return

    if not hasattr(st, "fragment"):
        st.warning(
            "Auto-refresh requires a newer Streamlit version. Manual refresh is still available."
        )
        return

    @st.fragment(run_every=timedelta(seconds=interval_seconds))
    def auto_refresh_worker():
        now = pd.Timestamp.now()
        last_refresh = st.session_state.get("last_auto_refresh_at")

        if last_refresh is None:
            st.session_state["last_auto_refresh_at"] = now
            st.caption(
                f"Live mode is active. Next automatic update in {format_refresh_interval(interval_seconds)}."
            )
            return

        elapsed_seconds = (now - last_refresh).total_seconds()
        if elapsed_seconds < interval_seconds:
            remaining_seconds = max(1, int(interval_seconds - elapsed_seconds))
            st.caption(
                f"Live mode is active. Next automatic update in about {remaining_seconds} seconds."
            )
            return

        try:
            refresh_market_data()
            st.session_state["last_auto_refresh_at"] = now
            st.session_state["auto_refresh_message"] = (
                f"Live market data updated at {format_datetime_label(now)}."
            )
        except requests.exceptions.RequestException as error:
            st.session_state["auto_refresh_message"] = (
                f"Live update paused because the API connection failed: {error}"
            )
        except Exception as error:
            st.session_state["auto_refresh_message"] = (
                f"Live update could not complete: {error}"
            )

        st.rerun()

    auto_refresh_worker()


def format_date_label(value):
    return pd.to_datetime(value).strftime("%A, %d %b %Y")


def format_datetime_label(value):
    return pd.to_datetime(value).strftime("%A, %d %b %Y, %I:%M %p")


def format_precise_datetime_label(value):
    return pd.to_datetime(value).strftime("%A, %d %b %Y, %I:%M:%S %p")


def format_currency(value, symbol="$"):
    return f"{symbol}{value:,.2f}"


def format_large_number(value, symbol="$"):
    if value >= 1_000_000_000:
        return f"{symbol}{value / 1_000_000_000:,.2f}B"
    if value >= 1_000_000:
        return f"{symbol}{value / 1_000_000:,.2f}M"
    return f"{symbol}{value:,.2f}"


def format_compact_currency(value, symbol="$"):
    if value >= 1_000_000_000:
        return f"{symbol}{value / 1_000_000_000:,.2f}B"
    if value >= 1_000_000:
        return f"{symbol}{value / 1_000_000:,.2f}M"
    if value >= 1_000:
        return f"{symbol}{value / 1_000:,.2f}K"
    return f"{symbol}{value:,.2f}"


def table_height(row_count, row_height=44, header_height=42, max_height=320):
    """Return a compact dataframe height without leaving many empty rows."""
    return min(max_height, header_height + (max(1, row_count) * row_height))


def render_metric_card(label, value):
    st.markdown(
        f"""
        <div class="metric-card">
            <div class="metric-label">{escape(label)}</div>
            <div class="metric-value">{escape(value)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(title, message, action_text=None):
    action_html = ""
    if action_text:
        action_html = f'<div class="empty-state-action">{escape(action_text)}</div>'

    st.markdown(
        f"""
        <div class="empty-state">
            <div class="empty-state-marker">i</div>
            <div>
                <div class="empty-state-title">{escape(title)}</div>
                <div class="empty-state-message">{escape(message)}</div>
                {action_html}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_status(message, status_type="success"):
    st.markdown(
        f"""
        <div class="sidebar-status {escape(status_type)}">
            {escape(message)}
        </div>
        """,
        unsafe_allow_html=True,
    )


def calculate_price_changes(data, selected_coins):
    """Compare latest and previous price records for selected coins."""
    changes = []

    for coin in selected_coins:
        coin_rows = data[data["name"] == coin].sort_values("date")

        if len(coin_rows) < 2:
            continue

        previous_record = coin_rows.iloc[-2]
        latest_record = coin_rows.iloc[-1]
        change = latest_record["price"] - previous_record["price"]
        percent_change = (change / previous_record["price"]) * 100

        changes.append(
            {
                "name": coin,
                "latest_price": latest_record["price"],
                "change": change,
                "percent_change": percent_change,
                "latest_date": latest_record["date"],
            }
        )

    return changes


def calculate_performance_summary(data):
    """Create ranking and volatility metrics for the selected data."""
    columns = [
        "Cryptocurrency",
        "Latest Price",
        "Average Price",
        "Latest Volume",
        "Price Change",
        "Price Change %",
        "Volatility %",
        "Highest Price",
        "Lowest Price",
        "Records",
    ]
    rows = []

    if data.empty:
        return pd.DataFrame(columns=columns)

    for coin in sorted(data["name"].unique()):
        coin_rows = data[data["name"] == coin].sort_values("date")
        first_price = coin_rows["price"].iloc[0]
        latest_price = coin_rows["price"].iloc[-1]
        latest_volume = coin_rows["volume"].iloc[-1]
        average_price = coin_rows["price"].mean()
        highest_price = coin_rows["price"].max()
        lowest_price = coin_rows["price"].min()
        price_change = latest_price - first_price
        price_change_percent = (
            (price_change / first_price) * 100 if first_price else 0
        )
        returns = coin_rows["price"].pct_change().dropna()
        volatility = returns.std() * 100 if not returns.empty else 0

        rows.append(
            {
                "Cryptocurrency": coin,
                "Latest Price": latest_price,
                "Average Price": average_price,
                "Latest Volume": latest_volume,
                "Price Change": price_change,
                "Price Change %": price_change_percent,
                "Volatility %": volatility,
                "Highest Price": highest_price,
                "Lowest Price": lowest_price,
                "Records": len(coin_rows),
            }
        )

    if not rows:
        return pd.DataFrame(columns=columns)

    return pd.DataFrame(rows, columns=columns).sort_values(
        "Price Change %",
        ascending=False,
    )


def create_html_report(
    filtered_data,
    summary_data,
    start_date,
    end_date,
    currency_code,
    currency_symbol,
):
    """Create a downloadable HTML report from selected analysis results."""
    report_table = filtered_data[
        ["display_date", "name", "price", "volume"]
    ].rename(
        columns={
            "display_date": "Date and Time",
            "name": "Cryptocurrency",
            "price": f"Price ({currency_code})",
            "volume": f"Volume ({currency_code})",
        }
    )
    report_table = report_table.sort_values(["Cryptocurrency", "Date and Time"])

    formatted_summary = summary_data.copy()
    for column in ["Latest Price", "Average Price", "Latest Volume", "Price Change"]:
        formatted_summary[column] = formatted_summary[column].map(
            lambda value: f"{currency_symbol}{value:,.2f}"
        )
    for column in ["Price Change %", "Volatility %"]:
        formatted_summary[column] = formatted_summary[column].map(lambda value: f"{value:.2f}%")

    html = f"""
    <!doctype html>
    <html>
    <head>
        <meta charset="utf-8">
        <title>Cryptocurrency Market Analysis Report</title>
        <style>
            body {{
                background: #0f172a;
                color: #e5eefb;
                font-family: Arial, sans-serif;
                margin: 32px;
            }}
            h1, h2 {{ color: #ffffff; }}
            .meta {{
                color: #aebbd0;
                margin-bottom: 24px;
            }}
            table {{
                border-collapse: collapse;
                margin-bottom: 28px;
                width: 100%;
            }}
            th, td {{
                border: 1px solid #334155;
                padding: 9px 10px;
                text-align: left;
            }}
            th {{
                background: #1e293b;
            }}
            tr:nth-child(even) {{
                background: #111c31;
            }}
        </style>
    </head>
    <body>
        <h1>Cryptocurrency Market Analysis Report</h1>
        <div class="meta">
            Generated from selected dashboard filters<br>
            Analysis period: {format_date_label(start_date)} to {format_date_label(end_date)}<br>
            Generated at: {format_datetime_label(pd.Timestamp.now())}
        </div>
        <h2>Performance Ranking</h2>
        {formatted_summary.to_html(index=False, escape=False)}
        <h2>Filtered Market Records</h2>
        {report_table.to_html(index=False, escape=False)}
    </body>
    </html>
    """
    return html.encode("utf-8")


def render_price_change_card(change, currency_symbol):
    direction = "positive" if change["change"] >= 0 else "negative"
    sign = "+" if change["change"] >= 0 else ""
    st.markdown(
        f"""
        <div class="change-card">
            <div class="change-title">{escape(change["name"])}</div>
            <div class="change-price">{escape(format_currency(change["latest_price"], currency_symbol))}</div>
            <div class="change-pill {direction}">
                {sign}{escape(format_currency(change["change"], currency_symbol))}
                ({sign}{change["percent_change"]:.2f}%)
            </div>
            <div class="change-date">Latest: {escape(format_datetime_label(change["latest_date"]))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_performer_card(label, coin_name, value):
    st.markdown(
        f"""
        <div class="performer-card">
            <div class="performer-label">{escape(label)}</div>
            <div class="performer-name">{escape(coin_name)}</div>
            <div class="performer-value">{escape(value)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_market_snapshot(
    filtered_data,
    latest_records,
    performance_summary,
    price_changes,
    currency_symbol,
    currency_label,
    start_date,
    end_date,
):
    """Render a professional market snapshot tab."""
    if performance_summary.empty or latest_records.empty:
        return

    snapshot_row = performance_summary.iloc[0]
    coin_name = snapshot_row["Cryptocurrency"]
    coin_latest = latest_records[latest_records["name"] == coin_name]
    if coin_latest.empty:
        coin_latest = latest_records.sort_values("price", ascending=False).head(1)
        coin_name = coin_latest.iloc[0]["name"]

    latest_row = coin_latest.iloc[-1]
    latest_change = next(
        (change for change in price_changes if change["name"] == coin_name),
        None,
    )

    if latest_change:
        change_value = latest_change["change"]
        change_percent = latest_change["percent_change"]
    else:
        change_value = snapshot_row["Price Change"]
        change_percent = snapshot_row["Price Change %"]

    direction = "positive" if change_value >= 0 else "negative"
    sign = "+" if change_value >= 0 else ""
    price_leader = latest_records.loc[latest_records["price"].idxmax()]
    volume_leader = latest_records.loc[latest_records["volume"].idxmax()]
    positive_count = int((performance_summary["Price Change %"] >= 0).sum())
    total_count = max(1, len(performance_summary))
    bullish_percent = round((positive_count / total_count) * 100)
    bearish_percent = 100 - bullish_percent
    sentiment_label = "Bullish" if bullish_percent >= 50 else "Bearish"
    sentiment_class = "positive" if bullish_percent >= 50 else "negative"

    live_snapshot = pd.DataFrame()
    live_market_cap = None
    live_price = latest_row["price"]
    live_volume = latest_row["volume"]
    live_time = latest_row["date"]

    if st.session_state.get("auto_refresh_enabled", False):
        try:
            live_snapshot = load_live_snapshot(
                sorted(performance_summary["Cryptocurrency"].unique()),
                currency_label,
            )
            selected_live = live_snapshot[live_snapshot["name"] == coin_name]
            if not selected_live.empty:
                live_row = selected_live.iloc[-1]
                live_price = live_row["live_price"]
                live_volume = live_row["live_volume"]
                live_market_cap = live_row.get("live_market_cap")
                live_time = live_row["snapshot_time"]
        except requests.exceptions.RequestException:
            live_snapshot = pd.DataFrame()
    else:
        live_snapshot = latest_records.rename(
            columns={
                "price": "live_price",
                "volume": "live_volume",
                "date": "snapshot_time",
            }
        )[["name", "live_price", "live_volume", "snapshot_time"]]

    market_cap_text = (
        format_large_number(live_market_cap, currency_symbol)
        if pd.notna(live_market_cap)
        else "Live fetch needed"
    )

    st.markdown(
        f"""
        <section class="market-snapshot">
            <div class="snapshot-main">
                <div class="snapshot-kicker">Market Snapshot</div>
                <div class="snapshot-title">{escape(coin_name)}</div>
                <div class="snapshot-price">{escape(format_currency(live_price, currency_symbol))}</div>
                <div class="snapshot-change {direction}">
                    {sign}{escape(format_currency(change_value, currency_symbol))}
                    ({sign}{change_percent:.2f}%)
                </div>
                <div class="snapshot-meta">
                    {escape(format_date_label(start_date))} to {escape(format_date_label(end_date))}
                    • {escape(currency_label)}
                </div>
            </div>
            <div class="snapshot-stats">
                <div class="snapshot-stat">
                    <span>Market Cap</span>
                    <strong>{escape(market_cap_text)}</strong>
                </div>
                <div class="snapshot-stat">
                    <span>Latest 24h Volume</span>
                    <strong>{escape(format_large_number(live_volume, currency_symbol))}</strong>
                </div>
                <div class="snapshot-stat">
                    <span>Highest Price</span>
                    <strong>{escape(format_currency(snapshot_row["Highest Price"], currency_symbol))}</strong>
                </div>
                <div class="snapshot-stat">
                    <span>Lowest Price</span>
                    <strong>{escape(format_currency(snapshot_row["Lowest Price"], currency_symbol))}</strong>
                </div>
                <div class="snapshot-stat">
                    <span>Price Leader</span>
                    <strong>{escape(price_leader["name"])}</strong>
                </div>
                <div class="snapshot-stat">
                    <span>Volume Leader</span>
                    <strong>{escape(volume_leader["name"])}</strong>
                </div>
                <div class="snapshot-stat">
                    <span>Selected Records</span>
                    <strong>{int(performance_summary["Records"].sum())}</strong>
                </div>
            </div>
        </section>
        <section class="sentiment-panel">
            <div>
                <div class="snapshot-kicker">Market Sentiment</div>
                <div class="sentiment-title {sentiment_class}">{escape(sentiment_label)}</div>
                <div class="snapshot-meta">Based on selected coins' price movement in the chosen period.</div>
            </div>
            <div class="sentiment-bars">
                <div class="sentiment-row">
                    <span>Bullish</span>
                    <strong>{bullish_percent}%</strong>
                </div>
                <div class="sentiment-track">
                    <div class="sentiment-fill positive-fill" style="width: {bullish_percent}%;"></div>
                </div>
                <div class="sentiment-row bearish">
                    <span>Bearish</span>
                    <strong>{bearish_percent}%</strong>
                </div>
                <div class="sentiment-track">
                    <div class="sentiment-fill negative-fill" style="width: {bearish_percent}%;"></div>
                </div>
            </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    range_choice = st.radio(
        "Snapshot time range",
        options=["24H", "7D", "30D", "All"],
        horizontal=True,
        key="snapshot_time_range",
    )
    max_time = filtered_data["date"].max()
    if range_choice == "24H":
        chart_data = filtered_data[filtered_data["date"] >= max_time - timedelta(days=1)]
    elif range_choice == "7D":
        chart_data = filtered_data[filtered_data["date"] >= max_time - timedelta(days=7)]
    elif range_choice == "30D":
        chart_data = filtered_data[filtered_data["date"] >= max_time - timedelta(days=30)]
    else:
        chart_data = filtered_data

    if chart_data.empty:
        chart_data = filtered_data

    chart_col, live_col = st.columns((1.45, 1))
    with chart_col:
        st.subheader("Price Movement")
        if HAS_PLOTLY:
            snapshot_chart = px.line(
                chart_data,
                x="date",
                y="price",
                color="name",
                markers=True,
                title=f"Selected Coins - {range_choice}",
                labels={
                    "date": "Date",
                    "price": f"Price ({currency_label})",
                    "name": "Cryptocurrency",
                },
                custom_data=["display_date", "volume"],
                template=CHART_TEMPLATE,
            )
            snapshot_chart.update_traces(
                hovertemplate=f"<b>%{{fullData.name}}</b><br>%{{customdata[0]}}<br>Price: {currency_symbol}%{{y:,.2f}}<br>Volume: {currency_symbol}%{{customdata[1]:,.2f}}<extra></extra>"
            )
            style_chart(snapshot_chart, 390)
            snapshot_chart.update_layout(hovermode="x unified", legend_title_text="Coin")
            snapshot_chart.update_xaxes(tickformat="%a, %d %b<br>%I:%M %p")
            st.plotly_chart(snapshot_chart, use_container_width=True)
        else:
            st.line_chart(
                chart_data.pivot_table(
                    index="date",
                    columns="name",
                    values="price",
                    aggfunc="mean",
                )
            )

    with live_col:
        st.subheader("Live Comparison")
        if live_snapshot.empty:
            render_empty_state(
                "Live Snapshot Unavailable",
                "The stored snapshot is visible, but the live API data could not be loaded right now.",
                "Try again after a moment.",
            )
        elif HAS_PLOTLY:
            live_snapshot["display_time"] = live_snapshot["snapshot_time"].apply(
                format_datetime_label
            )
            live_chart = px.bar(
                live_snapshot.sort_values("live_price", ascending=False),
                x="name",
                y="live_price",
                color="name",
                title="Current Live Price",
                labels={
                    "name": "Cryptocurrency",
                    "live_price": f"Live Price ({currency_label})",
                },
                custom_data=["display_time", "live_volume"],
                template=CHART_TEMPLATE,
            )
            live_chart.update_traces(
                hovertemplate=f"<b>%{{x}}</b><br>%{{customdata[0]}}<br>Live Price: {currency_symbol}%{{y:,.2f}}<br>Volume: {currency_symbol}%{{customdata[1]:,.2f}}<extra></extra>"
            )
            style_chart(live_chart, 390)
            live_chart.update_layout(showlegend=False)
            st.plotly_chart(live_chart, use_container_width=True)
            st.caption(f"Live data checked: {format_datetime_label(live_time)}")
        else:
            st.bar_chart(live_snapshot.set_index("name")["live_price"])


def style_chart(chart, height):
    chart.update_layout(
        height=height,
        paper_bgcolor="rgba(0, 0, 0, 0)",
        plot_bgcolor="rgba(0, 0, 0, 0)",
        font=dict(color="#dbe4ef"),
        margin=dict(l=20, r=20, t=60, b=20),
    )
    return chart


def render_coin_manager(data):
    """Render Admin controls for adding/removing tracked cryptocurrencies."""
    tracked_coins = load_coin_config()

    st.write("Tracked Coin Manager")
    st.caption(
        "Add or remove coins used for future fetches. Removing a coin does not delete old saved records."
    )

    coin_rows = []
    record_counts = {}
    if not data.empty and "name" in data.columns:
        record_counts = data["name"].value_counts().to_dict()

    for coin_id, coin_name in sorted(tracked_coins.items(), key=lambda item: item[1]):
        coin_rows.append(
            {
                "CoinGecko ID": coin_id,
                "Display Name": coin_name,
                "Saved Records": int(record_counts.get(coin_name, 0)),
            }
        )

    st.dataframe(
        pd.DataFrame(coin_rows),
        use_container_width=True,
        hide_index=True,
        height=260,
    )

    add_col, remove_col = st.columns(2)
    with add_col:
        st.write("Add Coin")
        new_coin_id = st.text_input(
            "CoinGecko ID",
            placeholder="Example: chainlink",
            key="admin_new_coin_id",
        )
        new_coin_name = st.text_input(
            "Display name",
            placeholder="Example: Chainlink",
            key="admin_new_coin_name",
        )

        if st.button("Add Tracked Coin", use_container_width=True):
            clean_id = new_coin_id.strip().lower()
            clean_name = new_coin_name.strip()

            if not clean_id or not clean_name:
                st.warning("Enter both CoinGecko ID and display name.")
            elif clean_id in tracked_coins:
                st.warning("This CoinGecko ID is already being tracked.")
            elif clean_name in tracked_coins.values():
                st.warning("This display name is already being tracked.")
            else:
                tracked_coins[clean_id] = clean_name
                save_coin_config(tracked_coins)
                normalize_coin_names(tracked_coins)
                st.session_state["admin_message"] = (
                    f"{clean_name} added to tracked coins. Fetch latest data to collect records."
                )
                st.rerun()

    with remove_col:
        st.write("Remove Coin")
        removable_names = sorted(tracked_coins.values())
        selected_remove_name = st.selectbox(
            "Choose coin",
            options=removable_names,
            key="admin_remove_coin_name",
        )
        confirm_remove_coin = st.checkbox(
            "Remove from future fetches only.",
            key="confirm_remove_coin",
        )

        if st.button(
            "Remove Tracked Coin",
            disabled=not confirm_remove_coin or len(tracked_coins) <= 1,
            use_container_width=True,
        ):
            updated_coins = {
                coin_id: coin_name
                for coin_id, coin_name in tracked_coins.items()
                if coin_name != selected_remove_name
            }
            save_coin_config(updated_coins)
            st.session_state["admin_message"] = (
                f"{selected_remove_name} removed from future fetches."
            )
            st.rerun()


def clear_pending_comparison_delete():
    st.session_state.pop("pending_delete_comparison_label", None)
    st.session_state.pop("pending_delete_comparison_timestamp", None)


def delete_pending_comparison():
    timestamp = st.session_state.get("pending_delete_comparison_timestamp")
    if not timestamp:
        return

    deleted_count = delete_records_by_date(timestamp)
    clear_pending_comparison_delete()
    st.session_state["admin_message"] = (
        f"Deleted {deleted_count} records from the selected comparison."
    )
    st.session_state["reset_filters_after_admin_action"] = True
    st.rerun()


def render_delete_comparison_confirmation():
    label = st.session_state.get("pending_delete_comparison_label")
    if not label:
        return

    if hasattr(st, "dialog"):
        @st.dialog("Confirm Delete")
        def confirm_delete_dialog():
            st.warning("This action will permanently delete the selected comparison.")
            st.write(f"Selected comparison: {label}")
            cancel_col, delete_col = st.columns(2)
            with cancel_col:
                if st.button("Cancel", use_container_width=True):
                    clear_pending_comparison_delete()
                    st.rerun()
            with delete_col:
                if st.button("OK, Delete", use_container_width=True):
                    delete_pending_comparison()

        confirm_delete_dialog()
    else:
        st.warning("Confirm delete selected comparison?")
        st.write(f"Selected comparison: {label}")
        cancel_col, delete_col = st.columns(2)
        with cancel_col:
            if st.button("Cancel Delete", use_container_width=True):
                clear_pending_comparison_delete()
                st.rerun()
        with delete_col:
            if st.button("OK, Delete", use_container_width=True):
                delete_pending_comparison()


def render_admin_tab_nav(sections):
    """Render in-app Admin tab controls that survive Streamlit reruns."""
    if "admin_active_tab" not in st.session_state:
        st.session_state["admin_active_tab"] = sections[0]
    if st.session_state["admin_active_tab"] not in sections:
        st.session_state["admin_active_tab"] = sections[0]

    if hasattr(st, "segmented_control"):
        active_tab = st.segmented_control(
            "Admin section",
            options=sections,
            key="admin_active_tab",
            label_visibility="collapsed",
        )
    else:
        active_tab = st.radio(
            "Admin section",
            options=sections,
            index=sections.index(st.session_state["admin_active_tab"]),
            horizontal=True,
            key="admin_active_tab",
            label_visibility="collapsed",
        )

    return active_tab or st.session_state["admin_active_tab"]


def render_admin_tools(data):
    st.subheader("Admin Tools")

    admin_data = data.copy()
    if not admin_data.empty:
        admin_data["parsed_date"] = pd.to_datetime(admin_data["date"], errors="coerce")
        admin_data["price_numeric"] = pd.to_numeric(admin_data["price"], errors="coerce")
        admin_data["volume_numeric"] = pd.to_numeric(admin_data["volume"], errors="coerce")
        valid_data = admin_data.dropna(
            subset=["parsed_date", "name", "price_numeric", "volume_numeric"]
        )
        valid_data = valid_data[
            (valid_data["name"].astype(str).str.strip() != "")
            & (valid_data["price_numeric"] > 0)
            & (valid_data["volume_numeric"] >= 0)
        ].copy()
    else:
        valid_data = pd.DataFrame()

    active_admin_tab = render_admin_tab_nav(["Overview", "Coin Manager", "Record Tools"])

    if active_admin_tab == "Overview":
        if admin_data.empty:
            render_metric_card("Total Records", "0")
            render_empty_state(
                "No Records Available",
                "The admin dashboard is ready, but no market records have been collected yet.",
                "Open the Dashboard and use Fetch Latest Data to create the first comparison.",
            )
        elif valid_data.empty:
            st.warning("Records exist, but no valid market records are available for summary.")
            st.download_button(
                "Download Full Database CSV",
                data=admin_data.to_csv(index=False).encode("utf-8"),
                file_name="crypto_full_database.csv",
                mime="text/csv",
                use_container_width=True,
            )
        else:
            coins = sorted(valid_data["name"].unique())
            metric_col1, metric_col2, metric_col3 = st.columns(3)
            with metric_col1:
                render_metric_card("Total Records", f"{len(admin_data):,}")
            with metric_col2:
                render_metric_card("Tracked Coins", str(len(coins)))
            with metric_col3:
                render_metric_card(
                    "Comparison Updates",
                    str(valid_data["parsed_date"].nunique()),
                )

            summary_col1, summary_col2 = st.columns(2)
            with summary_col1:
                st.caption(
                    f"First record: {format_datetime_label(valid_data['parsed_date'].min())}"
                )
            with summary_col2:
                st.caption(
                    f"Latest update: {format_datetime_label(valid_data['parsed_date'].max())}"
                )

            latest_update_time = valid_data["parsed_date"].max()
            latest_preview = (
                valid_data[valid_data["parsed_date"] == latest_update_time]
                .sort_values("name")
                .rename(
                    columns={
                        "name": "Cryptocurrency",
                        "price_numeric": "Price (USD)",
                        "volume_numeric": "Volume (USD)",
                    }
                )
            )
            st.write("Latest Update Preview")
            st.caption(f"Comparison time: {format_datetime_label(latest_update_time)}")
            st.dataframe(
                latest_preview[["Cryptocurrency", "Price (USD)", "Volume (USD)"]],
                use_container_width=True,
                hide_index=True,
                height=260,
                column_config={
                    "Price (USD)": st.column_config.NumberColumn(
                        "Price (USD)",
                        format="$%.2f",
                    ),
                    "Volume (USD)": st.column_config.NumberColumn(
                        "Volume (USD)",
                        format="$%.2f",
                    ),
                },
            )

            with st.expander("Coin-wise record count", expanded=False):
                coin_counts = (
                    valid_data.groupby("name", as_index=False)
                    .agg(
                        Records=("id", "count"),
                        First_Record=("parsed_date", "min"),
                        Latest_Record=("parsed_date", "max"),
                    )
                    .rename(columns={"name": "Cryptocurrency"})
                    .sort_values("Cryptocurrency")
                )
                coin_counts["First Record"] = coin_counts["First_Record"].apply(
                    format_datetime_label
                )
                coin_counts["Latest Record"] = coin_counts["Latest_Record"].apply(
                    format_datetime_label
                )
                st.dataframe(
                    coin_counts[
                        ["Cryptocurrency", "Records", "First Record", "Latest Record"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                    height=280,
                )

    elif active_admin_tab == "Coin Manager":
        render_coin_manager(admin_data)

    elif active_admin_tab == "Record Tools":
        if admin_data.empty:
            render_empty_state(
                "No Record Tools Available",
                "There are no stored records to export, delete, or clear yet.",
                "Fetch market data first to enable record management.",
            )
        else:
            st.write("Full Database Export")
            export_data = admin_data.drop(
                columns=["parsed_date", "price_numeric", "volume_numeric"],
                errors="ignore",
            )
            st.download_button(
                "Download Full Database CSV",
                data=export_data.to_csv(index=False).encode("utf-8"),
                file_name="crypto_full_database.csv",
                mime="text/csv",
                use_container_width=True,
            )

            st.divider()
            if valid_data.empty:
                st.info("No valid comparison updates are available for deletion.")
            else:
                delete_col, clear_col = st.columns(2)
                with delete_col:
                    st.write("Delete Selected Comparison")
                    comparison_times = sorted(
                        valid_data["parsed_date"].drop_duplicates(),
                        reverse=True,
                    )
                    comparison_labels = {
                        format_precise_datetime_label(update_time): update_time
                        for update_time in comparison_times
                    }
                    selected_comparison_label = st.selectbox(
                        "Choose comparison update",
                        options=list(comparison_labels.keys()),
                        key="admin_selected_comparison",
                    )

                    if st.button(
                        "Delete Selected Comparison",
                        use_container_width=True,
                    ):
                        selected_timestamp = comparison_labels[selected_comparison_label]
                        st.session_state["pending_delete_comparison_label"] = (
                            selected_comparison_label
                        )
                        st.session_state["pending_delete_comparison_timestamp"] = (
                            selected_timestamp.strftime("%Y-%m-%d %H:%M:%S")
                        )
                        st.rerun()

                with clear_col:
                    st.write("Clear All Records")
                    clear_confirmation = st.text_input(
                        "Type CLEAR to confirm",
                        key="clear_all_confirmation",
                    )

                    if st.button(
                        "Clear All Records",
                        disabled=clear_confirmation != "CLEAR",
                        use_container_width=True,
                    ):
                        deleted_count = clear_all_records()
                        st.session_state["admin_message"] = (
                            f"Cleared {deleted_count} records from the project database."
                        )
                        st.session_state["reset_filters_after_admin_action"] = True
                        st.rerun()

                render_delete_comparison_confirmation()


st.markdown(
    """
    <style>
    header[data-testid="stHeader"] {
        background: transparent;
        height: 0;
    }
    [data-testid="stToolbar"] {
        display: none;
    }
    [data-testid="stDecoration"] {
        display: none;
    }
    .stApp {
        background:
            linear-gradient(180deg, rgba(15, 23, 42, 0.94) 0%, rgba(10, 15, 28, 0.98) 45%, rgba(8, 12, 22, 1) 100%);
    }
    .block-container {
        padding-top: 2rem;
        padding-bottom: 2.5rem;
    }
    section[data-testid="stSidebar"] {
        background: rgba(15, 23, 42, 0.88);
        border-right: 1px solid rgba(148, 163, 184, 0.16);
    }
    section[data-testid="stSidebar"] h2 {
        margin-bottom: 0.45rem;
    }
    section[data-testid="stSidebar"] hr {
        margin: 0.75rem 0 0.95rem;
    }
    .sidebar-status {
        border-radius: 8px;
        font-size: 0.78rem;
        font-weight: 800;
        line-height: 1.2;
        margin: 0.55rem 0 0.15rem;
        padding: 0.42rem 0.58rem;
    }
    .sidebar-status.success {
        background: rgba(16, 185, 129, 0.13);
        border: 1px solid rgba(74, 222, 128, 0.35);
        color: #4ade80;
    }
    .sidebar-status.error {
        background: rgba(248, 113, 113, 0.12);
        border: 1px solid rgba(248, 113, 113, 0.35);
        color: #fca5a5;
    }
    div.stButton > button {
        border-radius: 8px;
        border: 1px solid rgba(96, 165, 250, 0.42);
        background: rgba(37, 99, 235, 0.18);
        color: #eaf2ff;
        font-weight: 800;
        min-height: 2.65rem;
        transition: border-color 140ms ease, background 140ms ease;
    }
    div.stButton > button:hover {
        border-color: rgba(45, 212, 191, 0.72);
        background: rgba(20, 184, 166, 0.18);
        color: #ffffff;
    }
    div.stButton > button:disabled {
        border-color: rgba(148, 163, 184, 0.22);
        background: rgba(148, 163, 184, 0.10);
        color: #94a3b8;
    }
    .st-key-admin_active_tab div[data-testid="stSegmentedControl"] {
        border-bottom: 2px solid rgba(148, 163, 184, 0.18);
        margin: 0.35rem 0 1.25rem;
        padding-bottom: 0;
    }
    .st-key-admin_active_tab div[data-testid="stSegmentedControl"] [role="radiogroup"] {
        background: transparent !important;
        border: 0 !important;
        border-radius: 0 !important;
        box-shadow: none !important;
        display: flex;
        gap: 1.45rem;
    }
    .st-key-admin_active_tab div[data-testid="stSegmentedControl"] button {
        background: transparent !important;
        border: 0 !important;
        border-bottom: 3px solid transparent !important;
        border-radius: 0 !important;
        box-shadow: none !important;
        color: #ffffff !important;
        font-size: 0.95rem;
        font-weight: 800;
        line-height: 1.35;
        padding: 0.72rem 0 0.78rem;
        white-space: nowrap;
    }
    .st-key-admin_active_tab div[data-testid="stSegmentedControl"] button:hover,
    .st-key-admin_active_tab div[data-testid="stSegmentedControl"] button:focus {
        border-bottom-color: rgba(255, 75, 92, 0.55) !important;
        color: #ff4b5c !important;
        outline: none;
    }
    .st-key-admin_active_tab div[data-testid="stSegmentedControl"] button[aria-pressed="true"] {
        border-bottom-color: #ff4b5c !important;
        color: #ff4b5c !important;
    }
    .st-key-admin_active_tab [role="radiogroup"] {
        border-bottom: 2px solid rgba(148, 163, 184, 0.18);
        display: flex;
        gap: 1.45rem;
        margin: 0.35rem 0 1.25rem;
    }
    .st-key-admin_active_tab [role="radiogroup"] label {
        border-bottom: 3px solid transparent;
        color: #ffffff !important;
        font-weight: 800;
        padding: 0.72rem 0 0.78rem;
    }
    .st-key-admin_active_tab [role="radiogroup"] label:has(input:checked) {
        border-bottom-color: #ff4b5c;
        color: #ff4b5c !important;
    }
    .app-header {
        align-items: center;
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 8px;
        background: rgba(15, 23, 42, 0.70);
        display: flex;
        gap: 18px;
        padding: 22px 24px;
        margin-bottom: 1.3rem;
        box-shadow: 0 14px 32px rgba(2, 6, 23, 0.28);
    }
    .app-logo {
        align-items: center;
        background: rgba(15, 23, 42, 0.78);
        border: 1px solid rgba(255, 255, 255, 0.22);
        border-radius: 50%;
        box-shadow: 0 12px 28px rgba(37, 99, 235, 0.30);
        color: #ffffff;
        display: flex;
        flex: 0 0 58px;
        font-size: 1.75rem;
        font-weight: 900;
        height: 58px;
        justify-content: center;
        line-height: 1;
        overflow: hidden;
        width: 58px;
    }
    .app-logo img {
        height: 100%;
        object-fit: cover;
        width: 100%;
    }
    .app-logo-fallback {
        background: linear-gradient(135deg, #22d3ee 0%, #2563eb 48%, #ff4b5c 100%);
    }
    .app-title-wrap {
        min-width: 0;
    }
    .main-title {
        font-size: 2.2rem;
        font-weight: 800;
        margin-bottom: 0.2rem;
        color: #f8fafc;
    }
    .subtitle {
        color: #aebbd0;
        font-size: 1rem;
        max-width: 760px;
    }
    @media (max-width: 700px) {
        .app-header {
            align-items: flex-start;
            gap: 14px;
            padding: 18px;
        }
        .app-logo {
            flex-basis: 46px;
            font-size: 1.35rem;
            height: 46px;
            width: 46px;
        }
        .main-title {
            font-size: 1.55rem;
        }
    }
    .metric-card {
        background: rgba(15, 23, 42, 0.68);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 8px;
        min-height: 106px;
        padding: 16px;
        box-shadow: 0 12px 26px rgba(2, 6, 23, 0.22);
    }
    .metric-label {
        color: #a9b6c8;
        font-size: 0.82rem;
        font-weight: 700;
        line-height: 1.25;
        margin-bottom: 0.7rem;
    }
    .metric-value {
        color: #ffffff;
        font-size: 1.55rem;
        font-weight: 800;
        line-height: 1.15;
        white-space: nowrap;
    }
    .change-card {
        background: rgba(15, 23, 42, 0.68);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 8px;
        min-height: 138px;
        padding: 16px;
        box-shadow: 0 12px 26px rgba(2, 6, 23, 0.22);
    }
    .change-title {
        color: #a9b6c8;
        font-size: 0.82rem;
        font-weight: 800;
        margin-bottom: 0.5rem;
    }
    .change-price {
        color: #ffffff;
        font-size: 1.35rem;
        font-weight: 800;
        margin-bottom: 0.7rem;
    }
    .change-pill {
        border-radius: 999px;
        display: inline-block;
        font-size: 0.86rem;
        font-weight: 800;
        padding: 0.28rem 0.62rem;
    }
    .change-pill.positive {
        background: rgba(16, 185, 129, 0.15);
        color: #4ade80;
    }
    .change-pill.negative {
        background: rgba(248, 113, 113, 0.15);
        color: #f87171;
    }
    .change-date {
        color: #94a3b8;
        font-size: 0.76rem;
        margin-top: 0.75rem;
    }
    .performer-card {
        background: rgba(15, 23, 42, 0.68);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 8px;
        min-height: 124px;
        padding: 16px;
        box-shadow: 0 12px 26px rgba(2, 6, 23, 0.22);
    }
    .performer-label {
        color: #a9b6c8;
        font-size: 0.82rem;
        font-weight: 800;
        margin-bottom: 0.45rem;
    }
    .performer-name {
        color: #ffffff;
        font-size: 1.2rem;
        font-weight: 800;
        margin-bottom: 0.45rem;
    }
    .performer-value {
        color: #67e8f9;
        font-size: 1rem;
        font-weight: 800;
    }
    .market-snapshot {
        background: rgba(15, 23, 42, 0.76);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 8px;
        box-shadow: 0 16px 34px rgba(2, 6, 23, 0.28);
        display: grid;
        gap: 20px;
        grid-template-columns: minmax(260px, 0.9fr) minmax(420px, 1.6fr);
        margin: 1rem 0 1.2rem;
        padding: 20px;
    }
    .snapshot-main {
        border-right: 1px solid rgba(148, 163, 184, 0.16);
        padding-right: 18px;
    }
    .snapshot-kicker {
        color: #67e8f9;
        font-size: 0.76rem;
        font-weight: 900;
        letter-spacing: 0;
        margin-bottom: 0.45rem;
        text-transform: uppercase;
    }
    .snapshot-title {
        color: #ffffff;
        font-size: 1.45rem;
        font-weight: 900;
        line-height: 1.15;
        margin-bottom: 0.45rem;
    }
    .snapshot-price {
        color: #ffffff;
        font-size: 2rem;
        font-weight: 900;
        line-height: 1.12;
        margin-bottom: 0.55rem;
    }
    .snapshot-change {
        border-radius: 999px;
        display: inline-block;
        font-size: 0.88rem;
        font-weight: 900;
        padding: 0.32rem 0.68rem;
    }
    .snapshot-change.positive {
        background: rgba(16, 185, 129, 0.14);
        color: #4ade80;
    }
    .snapshot-change.negative {
        background: rgba(248, 113, 113, 0.14);
        color: #f87171;
    }
    .snapshot-meta {
        color: #94a3b8;
        font-size: 0.82rem;
        line-height: 1.45;
        margin-top: 0.8rem;
    }
    .snapshot-stats {
        display: grid;
        gap: 10px;
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .snapshot-stat {
        background: rgba(30, 41, 59, 0.42);
        border: 1px solid rgba(148, 163, 184, 0.13);
        border-radius: 8px;
        min-height: 78px;
        padding: 12px;
    }
    .snapshot-stat span {
        color: #9fb0c6;
        display: block;
        font-size: 0.76rem;
        font-weight: 800;
        line-height: 1.25;
        margin-bottom: 0.45rem;
    }
    .snapshot-stat strong {
        color: #ffffff;
        display: block;
        font-size: 1rem;
        font-weight: 900;
        line-height: 1.2;
        word-break: break-word;
    }
    .sentiment-panel {
        align-items: center;
        background: rgba(15, 23, 42, 0.66);
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 8px;
        display: grid;
        gap: 18px;
        grid-template-columns: minmax(220px, 0.75fr) minmax(360px, 1.4fr);
        margin: 0 0 1.2rem;
        padding: 16px 18px;
    }
    .sentiment-title {
        font-size: 1.35rem;
        font-weight: 900;
        line-height: 1.15;
    }
    .sentiment-title.positive {
        color: #4ade80;
    }
    .sentiment-title.negative {
        color: #f87171;
    }
    .sentiment-bars {
        display: grid;
        gap: 7px;
    }
    .sentiment-row {
        align-items: center;
        color: #dbe4ef;
        display: flex;
        font-size: 0.86rem;
        font-weight: 800;
        justify-content: space-between;
    }
    .sentiment-row.bearish {
        color: #fca5a5;
    }
    .sentiment-track {
        background: rgba(30, 41, 59, 0.82);
        border-radius: 999px;
        height: 10px;
        overflow: hidden;
    }
    .sentiment-fill {
        border-radius: 999px;
        height: 100%;
    }
    .positive-fill {
        background: #22c55e;
    }
    .negative-fill {
        background: #ef4444;
    }
    @media (max-width: 900px) {
        .market-snapshot {
            grid-template-columns: 1fr;
        }
        .snapshot-main {
            border-right: 0;
            border-bottom: 1px solid rgba(148, 163, 184, 0.16);
            padding-bottom: 16px;
            padding-right: 0;
        }
        .snapshot-stats {
            grid-template-columns: repeat(2, minmax(0, 1fr));
        }
        .sentiment-panel {
            grid-template-columns: 1fr;
        }
    }
    .empty-state {
        align-items: flex-start;
        background: rgba(15, 23, 42, 0.72);
        border: 1px solid rgba(96, 165, 250, 0.28);
        border-left: 4px solid #2dd4bf;
        border-radius: 8px;
        box-shadow: 0 16px 34px rgba(2, 6, 23, 0.26);
        display: flex;
        gap: 14px;
        margin-top: 1rem;
        padding: 18px 20px;
    }
    .empty-state-marker {
        align-items: center;
        background: rgba(45, 212, 191, 0.13);
        border: 1px solid rgba(45, 212, 191, 0.45);
        border-radius: 50%;
        color: #67e8f9;
        display: flex;
        flex: 0 0 34px;
        font-size: 1rem;
        font-weight: 900;
        height: 34px;
        justify-content: center;
        line-height: 1;
        width: 34px;
    }
    .empty-state-title {
        color: #ffffff;
        font-size: 1.1rem;
        font-weight: 800;
        margin-bottom: 0.32rem;
    }
    .empty-state-message {
        color: #b8c5d8;
        font-size: 0.95rem;
        line-height: 1.5;
    }
    .empty-state-action {
        color: #67e8f9;
        font-size: 0.86rem;
        font-weight: 800;
        margin-top: 0.75rem;
    }
    .home-card {
        background: rgba(15, 23, 42, 0.72);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 8px;
        min-height: 174px;
        padding: 22px;
        box-shadow: 0 16px 36px rgba(2, 6, 23, 0.28);
        margin-bottom: 0.8rem;
        border-top: 3px solid rgba(45, 212, 191, 0.78);
    }
    .home-card-title {
        color: #ffffff;
        font-size: 1.45rem;
        font-weight: 800;
        margin-bottom: 0.55rem;
    }
    .home-card-text {
        color: #aebbd0;
        font-size: 0.95rem;
        line-height: 1.5;
    }
    div[data-testid="stTabs"] button {
        font-weight: 800;
    }
    div[data-testid="stExpander"] {
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 8px;
        background: rgba(15, 23, 42, 0.38);
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    f"""
    <div class="app-header">
        {get_logo_html()}
        <div class="app-title-wrap">
            <div class="main-title">Cryptocurrency Market Trend Analyzer</div>
            <div class="subtitle">Track market trends, compare trading activity, and discover cryptocurrency performance insights.</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if "active_page" not in st.session_state:
    st.session_state["active_page"] = None

if st.session_state["active_page"] is None:
    st.subheader("Choose Workspace")

    dashboard_col, admin_col = st.columns(2)

    with dashboard_col:
        st.markdown(
            """
            <div class="home-card">
                <div class="home-card-title">Dashboard</div>
                <div class="home-card-text">
                    Analyze selected cryptocurrencies, compare price movement, review trading volume,
                    and export filtered market records.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("↗ Open Dashboard", use_container_width=True):
            st.session_state["active_page"] = "Dashboard"
            st.rerun()

    with admin_col:
        st.markdown(
            """
            <div class="home-card">
                <div class="home-card-title">Admin Tools</div>
                <div class="home-card-text">
                    View project data totals, manage stored comparison updates,
                    and clear records when preparing a fresh demo.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("↗ Open Admin Tools", use_container_width=True):
            st.session_state["active_page"] = "Admin Tools"
            st.rerun()

    st.stop()

page = st.session_state["active_page"]

back_col, spacer_col = st.columns((1, 5))
with back_col:
    if st.button("← Back to Home"):
        st.session_state["active_page"] = None
        st.rerun()

if "admin_message" in st.session_state:
    st.success(st.session_state.pop("admin_message"))

if page == "Dashboard":
    with st.sidebar:
        st.header("Data Update")

        if st.button("Fetch Latest Data", use_container_width=True):
            with st.spinner("Fetching latest market data..."):
                try:
                    refresh_market_data()
                    st.session_state["last_auto_refresh_at"] = pd.Timestamp.now()
                    reset_date_filter()
                    render_sidebar_status("Updated successfully.")
                except requests.exceptions.RequestException as error:
                    render_sidebar_status(f"API error: {error}", "error")
                except Exception as error:
                    render_sidebar_status(f"Refresh failed: {error}", "error")
        st.divider()

df = load_data()
raw_df = load_raw_data()

if st.session_state.pop("reset_filters_after_admin_action", False):
    st.session_state["selected_coins"] = []
    reset_date_filter()

if page == "Admin Tools":
    render_admin_tools(raw_df)
    st.stop()

if df.empty:
    render_empty_state(
        "No Market Data Available",
        "The dashboard is ready, but no cryptocurrency records have been loaded yet.",
        "Use Fetch Latest Data from the sidebar to collect the first market update.",
    )
    st.stop()

last_updated = df["date"].max()
st.caption(f"Last updated: {format_datetime_label(last_updated)}")

with st.sidebar:
    st.header("Dashboard Filters")

    coins = sorted(df["name"].unique())
    if "selected_coins" not in st.session_state:
        st.session_state["selected_coins"] = []
    if "date_filter" not in st.session_state:
        st.session_state["date_filter"] = DATE_FILTER_PROMPT

    quick_col1, quick_col2 = st.columns(2)
    with quick_col1:
        if st.button("Select All", use_container_width=True):
            st.session_state["selected_coins"] = coins
            reset_date_filter()
    with quick_col2:
        if st.button("Clear", use_container_width=True):
            st.session_state["selected_coins"] = []
            reset_date_filter()

    selected_coins = st.multiselect(
        "Select cryptocurrencies",
        options=coins,
        key="selected_coins",
        on_change=reset_date_filter,
    )

    min_date = df["date"].min().date()
    max_date = df["date"].max().date()

    date_filter = st.selectbox(
        "Date filter",
        options=[
            DATE_FILTER_PROMPT,
            "All Data",
            "Today",
            "Last 7 Days",
            "Last 30 Days",
            "Custom Range",
        ],
        key="date_filter",
    )
    date_status_slot = st.empty()

    if date_filter == "Today":
        start_date = max_date
        end_date = max_date
        date_status_slot.caption(f"Showing records for {format_date_label(max_date)}.")
    elif date_filter == "Last 7 Days":
        start_date = max(min_date, max_date - timedelta(days=7))
        end_date = max_date
        date_status_slot.caption(
            f"Showing records from {format_date_label(start_date)} to {format_date_label(end_date)}."
        )
    elif date_filter == "Last 30 Days":
        start_date = max(min_date, max_date - timedelta(days=30))
        end_date = max_date
        date_status_slot.caption(
            f"Showing records from {format_date_label(start_date)} to {format_date_label(end_date)}."
        )
    elif date_filter == "Custom Range":
        selected_dates = st.date_input(
            "Select custom date range",
            value=(min_date, max_date),
            min_value=min_date,
            max_value=max_date,
            key="custom_date_range",
        )

        if isinstance(selected_dates, tuple) and len(selected_dates) == 2:
            start_date, end_date = selected_dates
        elif isinstance(selected_dates, tuple) and len(selected_dates) == 1:
            start_date = end_date = selected_dates[0]
        elif not selected_dates:
            start_date = min_date
            end_date = max_date
        else:
            start_date = end_date = selected_dates

        date_status_slot.caption(
            f"Selected range: {format_date_label(start_date)} to {format_date_label(end_date)}."
        )
    else:
        start_date = min_date
        end_date = max_date
        if date_filter == "All Data":
            date_status_slot.caption(
                f"Showing all records from {format_date_label(start_date)} to {format_date_label(end_date)}."
            )

    currency_code = st.radio(
        "Display currency",
        options=list(CURRENCY_OPTIONS.keys()),
        format_func=lambda code: CURRENCY_OPTIONS[code]["label"],
        horizontal=True,
        key="display_currency",
    )

    st.write("Live Comparison")
    refresh_toggle = getattr(st, "toggle", st.checkbox)
    auto_refresh_enabled = refresh_toggle(
        "Auto-refresh charts",
        key="auto_refresh_enabled",
    )
    auto_refresh_interval = st.selectbox(
        "Refresh interval",
        options=[60, 180, 300],
        format_func=format_refresh_interval,
        key="auto_refresh_interval",
        disabled=not auto_refresh_enabled,
    )
    if "auto_refresh_message" in st.session_state:
        st.info(st.session_state.pop("auto_refresh_message"))
    run_auto_refresh(auto_refresh_enabled, auto_refresh_interval)

currency_config = CURRENCY_OPTIONS[currency_code]
currency_symbol = currency_config["symbol"]
currency_label = currency_code
analysis_df = df.copy()
analysis_df["price"] = analysis_df[currency_config["price_column"]]
analysis_df["volume"] = analysis_df[currency_config["volume_column"]]
analysis_df = analysis_df.dropna(subset=["price", "volume"])
analysis_df = analysis_df[(analysis_df["price"] > 0) & (analysis_df["volume"] >= 0)]

if not selected_coins:
    render_empty_state(
        "Select Cryptocurrencies To Begin",
        "Choose one or more coins from the sidebar to generate summary cards, charts, and price movement analysis.",
        "Tip: use Select All for a full market comparison.",
    )
    st.stop()

if date_filter == DATE_FILTER_PROMPT:
    render_empty_state(
        "Select A Date Filter",
        "Your coins are selected. Now choose a date range from the sidebar so the dashboard can show the correct comparison period.",
        "Available options: Today, Last 7 Days, Last 30 Days, Custom Range, or All Data.",
    )
    st.stop()

if start_date > end_date:
    render_empty_state(
        "Invalid Date Range",
        "The selected start date is after the end date, so the comparison period cannot be created.",
        "Please choose a start date that is before or equal to the end date.",
    )
    st.stop()

filtered = analysis_df[
    (analysis_df["name"].isin(selected_coins))
    & (analysis_df["date"].dt.date >= start_date)
    & (analysis_df["date"].dt.date <= end_date)
].copy()

if filtered.empty:
    render_empty_state(
        "No Records Match This Selection",
        "The selected coins do not have stored records inside the chosen date range.",
        "Try a wider date range, choose different coins, or fetch the latest market data.",
    )
    st.stop()

filtered["display_date"] = filtered["date"].apply(format_datetime_label)
latest_records = filtered.sort_values("date").groupby("name").tail(1)
latest_price = latest_records["price"].mean()
highest_price = filtered["price"].max()
lowest_price = filtered["price"].min()
total_volume = latest_records["volume"].sum()

price_changes = calculate_price_changes(analysis_df, selected_coins)
performance_summary = calculate_performance_summary(filtered)
most_volatile = performance_summary.sort_values("Volatility %", ascending=False).iloc[0]
top_ranked = performance_summary.iloc[0]

snapshot_tab, overview_tab, price_tab, volume_tab, data_tab = st.tabs(
    [
        "Market Snapshot",
        "Overview",
        "Price Analysis",
        "Volume Analysis",
        "Data Table",
    ]
)

with snapshot_tab:
    render_market_snapshot(
        filtered,
        latest_records,
        performance_summary,
        price_changes,
        currency_symbol,
        currency_label,
        start_date,
        end_date,
    )

with overview_tab:
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        render_metric_card(
            "Average Latest Price",
            format_compact_currency(latest_price, currency_symbol),
        )
    with col2:
        render_metric_card("Highest Price", format_compact_currency(highest_price, currency_symbol))
    with col3:
        render_metric_card("Lowest Price", format_compact_currency(lowest_price, currency_symbol))
    with col4:
        render_metric_card("Latest 24h Volume", format_large_number(total_volume, currency_symbol))

    st.subheader("◇ Volatility Indicator")
    volatility_col1, volatility_col2, volatility_col3 = st.columns(3)
    with volatility_col1:
        render_performer_card(
            "Most Volatile Coin",
            most_volatile["Cryptocurrency"],
            f"{most_volatile['Volatility %']:.2f}%",
        )
    with volatility_col2:
        render_performer_card(
            "Top Ranked Coin",
            top_ranked["Cryptocurrency"],
            f"{top_ranked['Price Change %']:.2f}% change",
        )
    with volatility_col3:
        average_volatility = performance_summary["Volatility %"].mean()
        render_metric_card("Average Volatility", f"{average_volatility:.2f}%")

    st.subheader("◆ Top Performer")

    highest_price_row = latest_records.loc[latest_records["price"].idxmax()]
    highest_volume_row = latest_records.loc[latest_records["volume"].idxmax()]

    performer_cols = st.columns(3)
    with performer_cols[0]:
        render_performer_card(
            "Highest Latest Price",
            highest_price_row["name"],
            format_currency(highest_price_row["price"], currency_symbol),
        )
    with performer_cols[1]:
        render_performer_card(
            "Highest 24h Volume",
            highest_volume_row["name"],
            format_large_number(highest_volume_row["volume"], currency_symbol),
        )
    with performer_cols[2]:
        if price_changes:
            biggest_gainer = max(price_changes, key=lambda item: item["percent_change"])
            render_performer_card(
                "Biggest Price Increase",
                biggest_gainer["name"],
                f"+{biggest_gainer['percent_change']:.2f}%",
            )
        else:
            render_performer_card(
                "Biggest Price Increase",
                "Not available",
                "Fetch more records",
            )

    if price_changes:
        st.subheader("↕ Latest Price Change")

        for index in range(0, len(price_changes), 4):
            row_changes = price_changes[index : index + 4]
            change_cols = st.columns(len(row_changes))

            for column, change in zip(change_cols, row_changes):
                with column:
                    render_price_change_card(change, currency_symbol)
    else:
        st.info("Fetch more than one record for a coin to show price change indicators.")

    st.subheader("▤ Coin Performance Ranking")
    ranking_table = performance_summary.copy().reset_index(drop=True)
    ranking_table.insert(0, "Rank", ranking_table.index + 1)
    ranking_table["Latest Price"] = ranking_table["Latest Price"].map(
        lambda value: format_currency(value, currency_symbol)
    )
    ranking_table["Latest Volume"] = ranking_table["Latest Volume"].map(
        lambda value: format_large_number(value, currency_symbol)
    )
    ranking_table["Price Change %"] = ranking_table["Price Change %"].map(
        lambda value: f"{value:.2f}%"
    )
    ranking_table["Volatility %"] = ranking_table["Volatility %"].map(
        lambda value: f"{value:.2f}%"
    )
    st.dataframe(
        ranking_table[
            [
                "Rank",
                "Cryptocurrency",
                "Latest Price",
                "Latest Volume",
                "Price Change %",
                "Volatility %",
                "Records",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

with price_tab:
    st.subheader("⌁ Price Analysis")

    if not HAS_PLOTLY:
        st.warning("Install Plotly with `pip install plotly` to enable interactive charts.")

    if HAS_PLOTLY:
        price_chart = px.line(
            filtered,
            x="date",
            y="price",
            color="name",
            markers=True,
            title="Fetched Data Price Trend",
            labels={
                "date": "Date",
                "price": f"Price ({currency_label})",
                "name": "Cryptocurrency",
            },
            custom_data=["display_date"],
            template=CHART_TEMPLATE,
            log_y=True,
        )
        price_chart.update_traces(
            hovertemplate=f"<b>%{{customdata[0]}}</b><br>Price: {currency_symbol}%{{y:,.2f}}<extra>%{{fullData.name}}</extra>",
            selector=dict(mode="lines+markers"),
        )
        style_chart(price_chart, 330)
        price_chart.update_layout(
            hovermode="x unified",
            legend_title_text="Coin",
        )
        price_chart.update_xaxes(tickformat="%a, %d %b<br>%I:%M %p")
        st.plotly_chart(price_chart, use_container_width=True)
    else:
        st.write("Fetched Data Price Trend")
        price_data = filtered.pivot_table(
            index="date",
            columns="name",
            values="price",
            aggfunc="mean",
        )
        st.line_chart(price_data)

    avg_price = (
        filtered.groupby("name", as_index=False)["price"]
        .mean()
        .sort_values("price", ascending=False)
    )
    live_col, avg_col = st.columns((1, 1))
    with live_col:
        st.caption("Live market snapshot")
        try:
            live_snapshot = load_live_snapshot(selected_coins, currency_label)
            if live_snapshot.empty:
                render_empty_state(
                    "Live Chart Not Available",
                    "The live API did not return price data for the selected coins.",
                    "Try again after a moment.",
                )
            else:
                live_snapshot["display_time"] = live_snapshot["snapshot_time"].apply(
                    format_datetime_label
                )
                live_time = live_snapshot["snapshot_time"].max()

                if HAS_PLOTLY:
                    live_price_chart = px.bar(
                        live_snapshot.sort_values("live_price", ascending=False),
                        x="name",
                        y="live_price",
                        color="name",
                        title="Live Price Comparison",
                        labels={
                            "name": "Cryptocurrency",
                            "live_price": f"Live Price ({currency_label})",
                        },
                        custom_data=["display_time"],
                        template=CHART_TEMPLATE,
                        log_y=True,
                    )
                    live_price_chart.update_traces(
                        hovertemplate=f"<b>%{{x}}</b><br>%{{customdata[0]}}<br>Live Price: {currency_symbol}%{{y:,.2f}}<extra></extra>"
                    )
                    style_chart(live_price_chart, 300)
                    live_price_chart.update_layout(showlegend=False)
                    st.plotly_chart(live_price_chart, use_container_width=True)
                else:
                    st.bar_chart(live_snapshot.set_index("name")["live_price"])

                st.caption(f"Live snapshot updated: {format_datetime_label(live_time)}")
        except requests.exceptions.RequestException as error:
            render_empty_state(
                "Live Chart Connection Issue",
                "The stored fetched-data chart is still available, but the live API snapshot could not be loaded.",
                f"API message: {error}",
            )
        except Exception as error:
            render_empty_state(
                "Live Chart Could Not Load",
                "The fetched-data chart is still available, but the live chart could not be prepared.",
                f"Details: {error}",
            )

    with avg_col:
        if HAS_PLOTLY:
            avg_chart = px.bar(
                avg_price,
                x="name",
                y="price",
                color="name",
                title="Average Price Comparison",
                labels={
                    "name": "Cryptocurrency",
                    "price": f"Average Price ({currency_label})",
                },
                template=CHART_TEMPLATE,
                log_y=True,
            )
            style_chart(avg_chart, 300)
            avg_chart.update_layout(showlegend=False)
            st.plotly_chart(avg_chart, use_container_width=True)
        else:
            st.write("Average Price Comparison")
            st.bar_chart(avg_price.set_index("name")["price"])

    st.subheader("Volatility by Cryptocurrency")
    volatility_table = performance_summary[
        ["Cryptocurrency", "Volatility %", "Highest Price", "Lowest Price", "Records"]
    ].sort_values("Volatility %", ascending=False)
    st.dataframe(
        volatility_table,
        use_container_width=True,
        hide_index=True,
        height=table_height(len(volatility_table)),
        column_config={
            "Volatility %": st.column_config.NumberColumn(
                "Volatility %",
                format="%.2f%%",
            ),
            "Highest Price": st.column_config.NumberColumn(
                "Highest Price",
                format=currency_config["number_format"],
            ),
            "Lowest Price": st.column_config.NumberColumn(
                "Lowest Price",
                format=currency_config["number_format"],
            ),
        },
    )

with volume_tab:
    st.subheader("▥ Volume Analysis")

    volume_col1, volume_col2 = st.columns((1, 1))

    with volume_col1:
        if HAS_PLOTLY:
            volume_chart = px.bar(
                latest_records,
                x="name",
                y="volume",
                color="name",
                title="Latest 24h Trading Volume",
                labels={"name": "Cryptocurrency", "volume": f"Volume ({currency_label})"},
                custom_data=["display_date"],
                template=CHART_TEMPLATE,
            )
            volume_chart.update_traces(
                hovertemplate=f"<b>%{{x}}</b><br>%{{customdata[0]}}<br>Volume: {currency_symbol}%{{y:,.2f}}<extra></extra>"
            )
            style_chart(volume_chart, 380)
            volume_chart.update_layout(
                showlegend=False,
            )
            st.plotly_chart(volume_chart, use_container_width=True)
        else:
            st.write("Latest 24h Trading Volume")
            volume_data = latest_records.set_index("name")["volume"]
            st.bar_chart(volume_data)

    with volume_col2:
        if HAS_PLOTLY:
            pie_chart = go.Figure(
                data=[
                    go.Pie(
                        labels=latest_records["name"],
                        values=latest_records["volume"],
                        hole=0.45,
                    )
                ]
            )
            style_chart(pie_chart, 380)
            pie_chart.update_layout(
                title="Volume Share by Cryptocurrency",
            )
            st.plotly_chart(pie_chart, use_container_width=True)
        else:
            st.write("Volume Share by Cryptocurrency")
            st.dataframe(
                latest_records[["name", "volume"]].sort_values("volume", ascending=False),
                use_container_width=True,
            )

    if HAS_PLOTLY:
        volume_trend_chart = px.area(
            filtered,
            x="date",
            y="volume",
            color="name",
            title="Trading Volume Over Time",
            labels={
                "date": "Date",
                "volume": f"Volume ({currency_label})",
                "name": "Cryptocurrency",
            },
            custom_data=["display_date"],
            template=CHART_TEMPLATE,
        )
        volume_trend_chart.update_traces(
            hovertemplate=f"<b>%{{customdata[0]}}</b><br>Volume: {currency_symbol}%{{y:,.2f}}<extra>%{{fullData.name}}</extra>"
        )
        style_chart(volume_trend_chart, 390)
        volume_trend_chart.update_layout(
            hovermode="x unified",
            legend_title_text="Coin",
        )
        volume_trend_chart.update_xaxes(tickformat="%a, %d %b<br>%I:%M %p")
        st.plotly_chart(volume_trend_chart, use_container_width=True)
    else:
        st.write("Trading Volume Over Time")
        volume_trend_data = filtered.pivot_table(
            index="date",
            columns="name",
            values="volume",
            aggfunc="mean",
        )
        st.line_chart(volume_trend_data)

with data_tab:
    st.subheader("⇩ Report Export")
    report_col1, report_col2 = st.columns(2)
    with report_col1:
        st.download_button(
            "⇩ Download Analysis Report",
            data=create_html_report(
                filtered,
                performance_summary,
                start_date,
                end_date,
                currency_label,
                currency_symbol,
            ),
            file_name="crypto_analysis_report.html",
            mime="text/html",
            use_container_width=True,
        )
    with report_col2:
        st.download_button(
            "⇩ Download Performance Ranking",
            data=performance_summary.to_csv(index=False).encode("utf-8"),
            file_name="crypto_performance_ranking.csv",
            mime="text/csv",
            use_container_width=True,
        )

    st.subheader("▤ Filtered Market Data")
    st.caption("Records are grouped by update time so each refresh/comparison is easier to read.")

    table_data = (
        filtered[["display_date", "name", "price", "volume", "date"]]
        .sort_values("date", ascending=False)
        .rename(
            columns={
                "display_date": "Date and Time",
                "name": "Cryptocurrency",
                "price": f"Price ({currency_label})",
                "volume": f"Volume ({currency_label})",
            }
        )
    )
    price_column_label = f"Price ({currency_label})"
    volume_column_label = f"Volume ({currency_label})"

    for update_time, group in table_data.groupby("date", sort=False):
        display_time = format_precise_datetime_label(update_time)
        visible_group = (
            group[["Cryptocurrency", price_column_label, volume_column_label]]
            .sort_values("Cryptocurrency")
            .reset_index(drop=True)
        )

        with st.expander(
            f"{display_time} - {len(visible_group)} selected coin records",
            expanded=False,
        ):
            st.dataframe(
                visible_group,
                use_container_width=True,
                hide_index=True,
            )

    csv_data = table_data.drop(columns=["date"])
    csv = csv_data.to_csv(index=False).encode("utf-8")
    st.download_button(
        "⇩ Download Filtered Data",
        data=csv,
        file_name="crypto_market_data.csv",
        mime="text/csv",
    )
