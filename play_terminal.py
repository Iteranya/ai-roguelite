"""Play the terminal game: python play_terminal.py [--seed N] [campaign.json]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from controller import main

if __name__ == "__main__":
    main()
