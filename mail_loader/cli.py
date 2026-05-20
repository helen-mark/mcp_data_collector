import sys
import os
import logging
from pathlib import Path

script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, script_dir)

from main import main

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('email_collector.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)

if __name__ == "__main__":
    if not Path('config.yaml').exists():
        print("config.yaml not found!")
        input("Press Enter...")
        sys.exit(1)
    
    try:
        main()
        
        print()
        print("Finished!")
        print()
        
    except Exception as e:
        print(f"Error: {e}")
        logging.error(f"Error: {e}", exc_info=True)
        print()
    
    input("Press Enter...")