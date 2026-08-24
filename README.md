# Cryptocurrency Market Trend Analyzer

This project analyzes and visualizes cryptocurrency market data using Python, SQLite, Pandas, Matplotlib, Plotly, and Streamlit.

## Project Features

- Fetches latest cryptocurrency prices and 24-hour volume from CoinGecko.
- Stores market records in an SQLite database.
- Supports Bitcoin, Ethereum, Dogecoin, Solana, Cardano, XRP, Litecoin, and Polkadot.
- Provides sidebar filters for cryptocurrency and date range.
- Displays summary cards, price trends, volume charts, average price comparison, and volume share.
- Organizes analysis using Overview, Price Analysis, Volume Analysis, and Data Table tabs.
- Highlights top performers such as highest price, highest volume, and biggest price increase.
- Shows volatility indicators for selected cryptocurrencies.
- Ranks selected coins by performance, volume, and volatility metrics.
- Exports a professional HTML analysis report and performance ranking CSV.
- Provides a dashboard button to fetch the latest market data.
- Shows price change indicators by comparing the latest and previous stored prices.
- Shows the latest data update timestamp.
- Displays helpful no-data messages for empty filter results.
- Includes a separate Admin Tools page for viewing totals, clearing all records, and deleting one selected comparison.
- Shows coin-wise record counts, latest update preview, and full database export in Admin Tools.
- Allows filtered data download as a CSV file.

## Project Structure

```text
crypto_analyzer/
|-- analysis.py       # Console-based analysis and Matplotlib price chart
|-- dashboard.py      # Streamlit dashboard application
|-- database.py       # SQLite database connection and table setup
|-- fetch_data.py     # CoinGecko API fetch and database insert logic
|-- main.py           # Simple menu-driven project runner
|-- requirements.txt  # Python package requirements
|-- README.md         # Project documentation
`-- crypto.db         # SQLite database file
```

## Installation

Open a terminal in the project folder:

```powershell
cd D:\crypto_analyzer
```

Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
```

Install the required packages:

```powershell
pip install -r requirements.txt
```

## How to Run

Fetch latest cryptocurrency data:

```powershell
python fetch_data.py
```

Run console analysis:

```powershell
python analysis.py
```

Run the dashboard:

```powershell
streamlit run dashboard.py
```

Optional menu-based runner:

```powershell
python main.py
```

## Project Flow

```text
CoinGecko API -> fetch_data.py -> SQLite database -> Pandas analysis -> Streamlit dashboard
```

## Technologies Used

- Python
- SQLite
- Pandas
- NumPy
- Matplotlib
- Plotly
- Streamlit
- CoinGecko API

## Future Enhancements

- Add predictive analytics using machine learning.
- Add real-time auto-refresh.
- Add user preferences.
