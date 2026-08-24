from datetime import datetime
import json
from pathlib import Path

import requests
from requests.exceptions import SSLError
from urllib3.exceptions import InsecureRequestWarning

from database import create_connection, create_table, normalize_coin_names


COIN_CONFIG_FILE = Path("coins_config.json")

DEFAULT_COINS = {
    "bitcoin": "Bitcoin",
    "ethereum": "Ethereum",
    "dogecoin": "Dogecoin",
    "solana": "Solana",
    "cardano": "Cardano",
    "ripple": "XRP",
    "litecoin": "Litecoin",
    "polkadot": "Polkadot",
    "binancecoin": "BNB",
    "avalanche-2": "Avalanche",
}

COINS = DEFAULT_COINS.copy()
API_URL = "https://api.coingecko.com/api/v3/simple/price"


def load_coin_config():
    """Load the current tracked coin list from the project config file."""
    if not COIN_CONFIG_FILE.exists():
        return DEFAULT_COINS.copy()

    try:
        with COIN_CONFIG_FILE.open("r", encoding="utf-8") as file:
            coins = json.load(file)
    except (json.JSONDecodeError, OSError):
        return DEFAULT_COINS.copy()

    if not isinstance(coins, dict) or not coins:
        return DEFAULT_COINS.copy()

    clean_coins = {}
    for coin_id, coin_name in coins.items():
        coin_id = str(coin_id).strip().lower()
        coin_name = str(coin_name).strip()
        if coin_id and coin_name:
            clean_coins[coin_id] = coin_name

    return clean_coins or DEFAULT_COINS.copy()


def save_coin_config(coins):
    """Save the tracked coin list to the project config file."""
    clean_coins = {
        str(coin_id).strip().lower(): str(coin_name).strip()
        for coin_id, coin_name in coins.items()
        if str(coin_id).strip() and str(coin_name).strip()
    }
    with COIN_CONFIG_FILE.open("w", encoding="utf-8") as file:
        json.dump(clean_coins, file, indent=4)
    return clean_coins


def fetch_market_data(coins=None):
    """Fetch latest cryptocurrency prices and 24-hour volumes from CoinGecko."""
    coins = coins or load_coin_config()
    params = {
        "ids": ",".join(coins.keys()),
        "vs_currencies": "usd,inr",
        "include_market_cap": "true",
        "include_24hr_vol": "true",
    }

    try:
        response = requests.get(API_URL, params=params, timeout=15)
    except SSLError:
        print("SSL verification failed. Retrying API request for local project use...")
        requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)
        response = requests.get(API_URL, params=params, timeout=15, verify=False)

    response.raise_for_status()
    return response.json()


def save_market_data(data, coins=None):
    """Validate API data and save available coin records into SQLite."""
    coins = coins or load_coin_config()
    conn = create_connection()
    cursor = conn.cursor()
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    inserted_count = 0

    for coin_id, coin_name in coins.items():
        coin_data = data.get(coin_id, {})
        price_usd = coin_data.get("usd")
        volume_usd = coin_data.get("usd_24h_vol")
        price_inr = coin_data.get("inr")
        volume_inr = coin_data.get("inr_24h_vol")

        if price_usd is None or volume_usd is None:
            print(f"Skipped {coin_name}: data not available")
            continue

        cursor.execute(
            """
            INSERT INTO crypto_data (
                name, price, volume, date,
                price_usd, volume_usd, price_inr, volume_inr
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                coin_name,
                price_usd,
                volume_usd,
                current_time,
                price_usd,
                volume_usd,
                price_inr,
                volume_inr,
            ),
        )
        inserted_count += 1

    conn.commit()
    conn.close()
    return inserted_count


def main():
    """Create the table, fetch latest data, and store it in the database."""
    coins = load_coin_config()
    create_table()
    normalize_coin_names(coins)

    try:
        data = fetch_market_data(coins)
        inserted_count = save_market_data(data, coins)
        print(f"Inserted {inserted_count} cryptocurrency records successfully.")
    except requests.exceptions.RequestException as error:
        print("API connection error:", error)
    except Exception as error:
        print("Error:", error)


if __name__ == "__main__":
    main()
