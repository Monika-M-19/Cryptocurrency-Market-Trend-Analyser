from analysis import main as run_analysis
from database import create_table
from fetch_data import main as fetch_latest_data


def show_menu():
    print("\nCryptocurrency Market Trend Analyzer")
    print("1. Create database table")
    print("2. Fetch latest cryptocurrency data")
    print("3. Run basic analysis")
    print("4. Exit")


def main():
    while True:
        show_menu()
        choice = input("Enter your choice: ").strip()

        if choice == "1":
            create_table()
            print("Database table is ready.")
        elif choice == "2":
            fetch_latest_data()
        elif choice == "3":
            run_analysis()
        elif choice == "4":
            print("Exiting project menu.")
            break
        else:
            print("Invalid choice. Please select 1, 2, 3, or 4.")


if __name__ == "__main__":
    main()
