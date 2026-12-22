# Takhedrology

Educational Telegram bot for anesthesia and intensive care students.

## Features

- **Drugs Database** - Comprehensive drug information
- **Airway Management** - Techniques and procedures
- **Ventilator Settings** - Mechanical ventilation modes
- **Clinical Protocols** - Evidence-based guidelines
- **Lectures** - Educational content library
- **Medical Calculators** - Clinical calculation tools
- **MCQ Exams** - Practice questions and assessments
- **AI Assistant** - AI-powered learning support

## Tech Stack

- Python 3.12
- python-telegram-bot v22
- SQLite + SQLAlchemy 2.0 (async)
- Alembic (migrations)
- Pydantic (validation)
- pydantic-settings (configuration)

## Project Structure

```
takhedrology/
├── src/
│   ├── config/           # Configuration settings
│   ├── core/             # Core system components
│   │   ├── bot/          # Bot initialization
│   │   ├── database/     # SQLAlchemy setup
│   │   └── security/     # Authentication
│   ├── modules/          # Feature modules
│   │   ├── drugs/
│   │   ├── airway/
│   │   ├── ventilator/
│   │   ├── protocols/
│   │   ├── lectures/
│   │   ├── calculators/
│   │   ├── exams/
│   │   ├── ai_assistant/
│   │   └── admin/
│   ├── models/           # SQLAlchemy models
│   ├── services/         # Business logic
│   ├── handlers/         # Telegram handlers
│   ├── keyboards/        # Keyboard builders
│   ├── utils/            # Utility functions
│   └── states/           # Conversation states
├── migrations/           # Alembic migrations
├── tests/                # Test files
├── data/                 # Database files
├── docs/                 # Documentation
├── pyproject.toml        # Project configuration
├── alembic.ini           # Alembic configuration
└── main.py               # Entry point
```

## Setup Instructions

### Prerequisites

- Python 3.12 or higher
- pip or poetry

### Installation

1. **Clone the repository**
   ```bash
   git clone https://github.com/yourusername/takhedrology.git
   cd takhedrology
   ```

2. **Create virtual environment**
   ```bash
   python -m venv venv
   source venv/bin/activate  # Linux/Mac
   # or
   venv\Scripts\activate  # Windows
   ```

3. **Install dependencies**
   ```bash
   pip install -e .
   # or for development
   pip install -e ".[dev]"
   ```

4. **Configure environment**
   ```bash
   cp .env.example .env
   # Edit .env with your settings
   ```

5. **Get Telegram Bot Token**
   - Open Telegram and search for @BotFather
   - Create a new bot with /newbot
   - Copy the bot token to .env

6. **Run the bot**
   ```bash
   python main.py
   ```

### Development Setup

1. **Install development dependencies**
   ```bash
   pip install -e ".[dev]"
   ```

2. **Install pre-commit hooks**
   ```bash
   pre-commit install
   ```

3. **Run linting**
   ```bash
   ruff check src/
   ruff format src/
   ```

4. **Run type checking**
   ```bash
   mypy src/
   ```

5. **Run tests**
   ```bash
   pytest
   ```

### Database Migrations

1. **Create a migration**
   ```bash
   alembic revision --autogenerate -m "description"
   ```

2. **Apply migrations**
   ```bash
   alembic upgrade head
   ```

3. **Rollback migration**
   ```bash
   alembic downgrade -1
   ```

## Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `BOT_TOKEN` | Telegram bot token | Required |
| `DATABASE_URL` | Database connection string | `sqlite+aiosqlite:///data/takhedrology.db` |
| `ADMIN_IDS` | Comma-separated admin user IDs | Required |
| `LOG_LEVEL` | Logging level | `INFO` |
| `DEBUG` | Debug mode | `false` |

### Getting Admin IDs

1. Open Telegram
2. Search for @userinfobot
3. Send any message to get your user ID
4. Add IDs to ADMIN_IDS in .env (comma-separated)

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for detailed architecture documentation.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Run tests and linting
5. Submit a pull request

## License

MIT License - see [LICENSE](LICENSE) for details.
