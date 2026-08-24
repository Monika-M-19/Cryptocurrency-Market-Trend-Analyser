import matplotlib.pyplot as plt
import pandas as pd

from database import create_connection


def load_crypto_data():
    """Load clean cryptocurrency records from SQLite into a DataFrame."""
    conn = create_connection()
    df = pd.read_sql_query("SELECT * FROM crypto_data", conn)
    conn.close()

    if df.empty:
        return df

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    df = df.dropna(subset=["date", "name", "price", "volume"])
    df = df[(df["price"] > 0) & (df["volume"] >= 0)]
    return df.sort_values("date")


def print_summary(df):
    """Print basic statistics useful for project explanation."""
    summary = (
        df.groupby("name")
        .agg(
            records=("id", "count"),
            average_price=("price", "mean"),
            highest_price=("price", "max"),
            lowest_price=("price", "min"),
            latest_volume=("volume", "last"),
        )
        .round(2)
    )
    print("\nCryptocurrency Summary")
    print(summary)


def plot_price_trend(df):
    """Display a line chart showing price trend over time."""
    for coin in sorted(df["name"].unique()):
        subset = df[df["name"] == coin]
        plt.plot(subset["date"], subset["price"], marker="o", label=coin)

    plt.title("Cryptocurrency Price Trend")
    plt.xlabel("Date")
    plt.ylabel("Price (USD)")
    plt.xticks(rotation=45)
    plt.legend()
    plt.tight_layout()
    plt.show()


def main():
    df = load_crypto_data()

    if df.empty:
        print("No valid data found. Run python fetch_data.py first.")
        return

    print(df.head())
    print_summary(df)
    plot_price_trend(df)


if __name__ == "__main__":
    main()
