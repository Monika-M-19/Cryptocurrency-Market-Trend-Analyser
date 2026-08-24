import sqlite3


DB_NAME = "crypto.db"


def create_connection():
    """Create and return a connection to the SQLite database."""
    return sqlite3.connect(DB_NAME)


def create_table():
    """Create the cryptocurrency data table if it does not already exist."""
    conn = create_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS crypto_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL,
            volume REAL NOT NULL,
            date TEXT NOT NULL
        )
        """
    )

    existing_columns = {
        column[1] for column in cursor.execute("PRAGMA table_info(crypto_data)")
    }
    extra_columns = {
        "price_usd": "REAL",
        "volume_usd": "REAL",
        "price_inr": "REAL",
        "volume_inr": "REAL",
    }

    for column_name, column_type in extra_columns.items():
        if column_name not in existing_columns:
            cursor.execute(
                f"ALTER TABLE crypto_data ADD COLUMN {column_name} {column_type}"
            )

    cursor.execute(
        """
        UPDATE crypto_data
        SET price_usd = COALESCE(price_usd, price),
            volume_usd = COALESCE(volume_usd, volume)
        """
    )

    conn.commit()
    conn.close()


def normalize_coin_names(coin_map):
    """Update older lowercase coin names to display-friendly names."""
    conn = create_connection()
    cursor = conn.cursor()

    for coin_id, coin_name in coin_map.items():
        cursor.execute(
            "UPDATE crypto_data SET name = ? WHERE LOWER(name) = ?",
            (coin_name, coin_id),
        )

    conn.commit()
    conn.close()


def clear_all_records():
    """Delete every market record from the database."""
    conn = create_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM crypto_data")
    deleted_count = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted_count


def delete_records_by_date(record_date):
    """Delete all records saved for one comparison/update timestamp."""
    conn = create_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM crypto_data WHERE date = ?", (record_date,))
    deleted_count = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted_count
