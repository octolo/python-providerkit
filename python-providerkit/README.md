# python-providerkit

ProviderKit is a generic provider management library for Python. It provides a standardized way to manage, discover, and interact with multiple service providers in a unified manner.

## Installation

```bash
pip install providerkit
```

For development:

```bash
pip install -e .
pip install -e ".[test]"
```

## Usage

ProviderKit provides a mixin-based architecture for creating and managing providers.

### Basic Usage

```python
from providerkit import ProviderBase, get_providers

# Load providers from various sources
providers = get_providers(json="providers.json")
# or
providers = get_providers(dir_path="path/to/providers")
# or
providers = get_providers(config=[{"class": "mypackage.providers.MyProvider", "config": {...}}])

# Use providers
for provider in providers:
    print(f"{provider.display_name}: {provider.name}")
```

### Creating a Provider

Create a provider by inheriting from `ProviderBase`:

```python
from providerkit import ProviderBase

class EmailProvider(ProviderBase):
    name = "email"
    display_name = "Email Provider"
    description = "Sends emails via SMTP"
    
    def __init__(self, **kwargs):
        super().__init__(
            name="email",
            display_name="Email Provider",
            description="Sends emails via SMTP",
            **kwargs
        )
```

### Provider Discovery

ProviderKit can automatically discover providers from directories:

```python
from providerkit import autodiscover_providers

# Discover providers from a directory
providers = autodiscover_providers("path/to/providers", base_module="mypackage.providers")
```

### Loading from JSON

Create a JSON file with provider configurations:

```json
{
  "providers": [
    {
      "class": "mypackage.providers.EmailProvider",
      "config": {
        "smtp_host": "smtp.example.com",
        "smtp_port": 587
      }
    }
  ]
}
```

Load it:

```python
from providerkit import load_providers_from_json

providers = load_providers_from_json("providers.json")
```

### Loading from Configuration

```python
from providerkit import load_providers_from_config

config = [
    {
        "class": "mypackage.providers.EmailProvider",
        "config": {"smtp_host": "smtp.example.com"},
        "kwargs": {}
    }
]

providers = load_providers_from_config(config)
```

### Provider Mixins

ProviderKit uses a mixin-based architecture. All mixins are automatically included in `ProviderBase`:

- **`PackageMixin`**: Package dependency management and validation
- **`ConfigMixin`**: Configuration management and validation
- **`ServiceMixin`**: Business logic implementation and service methods
- **`UrlsMixin`**: URL routing and endpoint management (if applicable)

### Doing without the source for a while

A provider can have something to replace its source: a file, a mirror, a database. It says so in `find_fallback()`, and does it its own way. `call_service_with_fallback()` asks the source first, and only calls `find_fallback()` if the source cannot be reached:

```python
import json
from datetime import date
from pathlib import Path

import requests

from providerkit import Fallback, ProviderBase

class RatesProvider(ProviderBase):
    name = "rates"
    _default_services_cfg = {"rates": {"label": "Rates", "fields": {}}}

    def rates(self):
        response = requests.get("https://example.org/rates.json", timeout=10)
        response.raise_for_status()
        return response.json()

    def find_fallback(self, service_name, *args, **kwargs):
        # A file here. Try several means in turn if there are more, and return None without any.
        path = Path("rates.json")
        if path.exists():
            return Fallback(json.loads(path.read_text()), origin=path.name, day=date(2026, 12, 1))
        return None

outcome = RatesProvider().call_service_with_fallback("rates")
outcome.value        # the rates
outcome.is_fallback  # True if the source could not be reached
outcome.fallback     # then, its origin and its day
outcome.error        # and why the source could not be reached
```

- `call_service()` does not change: it never uses a fallback.
- Without a fallback, the error of the source is raised.
- `unreachable_errors` lists the errors that lead to the fallback: `OSError` by default, which includes those of `requests`, even an `HTTPError` such as a 404. List fewer to be stricter. A web API described with data only uses `UnreachableApi`: no answer, a server error or too many requests, but not a wrong key or address. Any other error is raised.
- ProviderKit does not read or store anything itself: that is up to the provider.

A provider can also list its means in `fallback_means`, so that an interface can show them. A `FileMeans` is a file that someone gives to the provider, which reads it with `fallback_file()`:

```python
import json

from providerkit import Fallback, FileMeans, ProviderBase

class RatesProvider(ProviderBase):
    name = "rates"
    fallback_means = (FileMeans("export", "Rates export", extensions=(".json",)),)

    def check_fallback_file(self, name, file):
        json.load(file)  # A ValueError refuses the file.

    def find_fallback(self, service_name, *args, **kwargs):
        deposited = self.fallback_file("export")
        if deposited is None:
            return None
        with deposited.open() as file:
            return Fallback(json.load(file), deposited.origin, deposited.day)
```

`register_fallback_file_finder()` says where the files are. django-providerkit does it, with a screen to deposit them. For any other means, declare a `FallbackMeans` and say what it holds in `describe_fallback()`.

#### Refusing a wrong answer

A site in maintenance often sends a web page as if it were the file. `check_source_file()` recognizes it, so that it is neither kept nor read:

```python
import io

def rates(self):
    url = "https://example.org/rates.json"
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    self.check_source_file(io.BytesIO(response.content), url)
    return response.json()
```

- By default, it refuses an empty file, a web page, and a file that is not of the type that its name announces: archives (`.zip`, `.xlsx`…), `.json`, `.geojson`, `.xml`, `.gpkg` and `.parquet`.
- It raises `InvalidFile`. `call_service_with_fallback()` then uses the fallback, as if the source were down.
- Set `source_file_type = ".zip"` if the name does not give the type, or `".html"` if the source sends web pages. Override `check_source_file()` for anything else.
- ProviderKit never calls it itself: providers that do not use it work as before.
- It only looks at the start of the file, or the end of an archive. A file that it accepts can still be damaged.

Outside a provider, `check_file(file, ".json")` does the same, and `call_with_fallback(ask, find_fallback, errors)` does the same with two functions.

## Architecture

ProviderKit uses a mixin-based architecture:

- Each provider inherits from `ProviderBase` which combines all mixins
- Mixins are organized in dedicated files for clear separation of concerns
- Providers can be discovered, queried, and used programmatically
- The system validates dependencies and configuration before allowing provider usage
- Every key of `config_keys` is required, except those that `config_optional` lists too

### Project Structure

```
python-providerkit/
├── src/providerkit/          # Main package
│   ├── kit/                  # Core provider infrastructure
│   │   ├── __init__.py       # ProviderBase class
│   │   ├── package.py        # PackageMixin
│   │   ├── config.py         # ConfigMixin
│   │   ├── service.py        # ServiceMixin
│   │   └── urls.py           # UrlsMixin
│   ├── providers/            # Provider implementations
│   ├── helpers/              # Utility functions
│   └── cli.py                # CLI interface
├── tests/                    # Test suite
└── docs/                     # Documentation
```

## CLI System

ProviderKit includes a flexible CLI system that discovers commands from:

1. **`commands/` directory**: A directory next to `cli.py` containing command modules
2. **`.commands.json` configuration file**: A JSON file that can specify:
   - `packages`: List of packages to discover commands from
   - `directories`: List of directories to scan for commands
   - `commands`: Direct command definitions

### Creating Commands

Commands can be created in two ways:

#### Method 1: Using the `Command` class

Create a file in the `commands/` directory (e.g., `commands/mycommand.py`):

```python
from clicommands.commands.base import Command

def _mycommand_command(args: list[str]) -> bool:
    """Description of what this command does."""
    # Command implementation
    print("Hello from mycommand!")
    return True

mycommand_command = Command(_mycommand_command, "Description of what this command does")
```

#### Method 2: Using functions ending with `_command`

```python
def mycommand_command(args: list[str]) -> bool:
    """Description of what this command does."""
    # Command implementation
    print("Hello from mycommand!")
    return True
```

### Command Structure

Commands receive a list of string arguments and return a boolean indicating success:

```python
def mycommand_command(args: list[str]) -> bool:
    """Command description for help text."""
    if not args:
        print("Usage: mycommand <arg1> <arg2>")
        return False
    
    # Process arguments
    arg1 = args[0]
    # ... command logic ...
    
    return True  # Success
```

## Environment Variables

### `ENVFILE_PATH`

The `ENVFILE_PATH` environment variable allows you to automatically specify the path to a `.env` file to load when starting services.

**Usage:**

```bash
# Absolute path
ENVFILE_PATH=/path/to/.env ./service.py dev install-dev

# Relative path (relative to project root)
ENVFILE_PATH=.env.local ./service.py quality lint
```

**Behavior:**

- If the path is relative, it is resolved relative to the project root
- The `.env` file is automatically loaded before command execution
- Uses `python-dotenv` to parse the file (installed automatically if needed)
- Works with `dev` and `cli` services

### `ENSURE_VIRTUALENV`

The `ENSURE_VIRTUALENV` environment variable allows you to automatically activate the `.venv` virtual environment if it exists, before executing commands.

**Usage:**

```bash
ENSURE_VIRTUALENV=1 ./service.py dev help
ENSURE_VIRTUALENV=1 ./service.py quality lint
```

**Behavior:**

- Must be set to `1` to be active
- Automatically activates the `.venv` virtual environment at the project root
- Modifies `sys.executable`, `PATH`, and `sys.path` to use the venv's Python
- Only works if the `.venv` directory exists
- Compatible with Windows and Unix

**Note:** The `ensure_virtualenv()` function is also automatically called by the main service, but `ENSURE_VIRTUALENV` allows you to force activation even in contexts where it might not be automatic.

## Web APIs described with data

`providerkit.api` calls a web API from a description: address, authentication, pages, fields and rules. It does not need Django. The key is given apart, in `secret`.

```python
from providerkit.api import ApiProvider

provider = ApiProvider(
    name="world_bank_population",
    display_name="World Bank, population",
    config={
        "url": "https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL",
        "params": {"format": "json"},
        "records": "1",
        "fields": {"country": {"path": "countryiso3code"}},
    },
)
```

A description can declare services, with their address, arguments and result shape. `provider_class` lets that configured provider inherit a ProviderKit base class, so the base keeps its normalization. The older import `providerkit_api` still loads the same classes.

Only public `https` addresses are called. `trusted_hosts` allows exceptions.

## Use Cases

- Multi-provider integrations (email, SMS, payment, etc.)
- Provider fallback mechanisms
- Provider discovery and selection
- Configuration validation across multiple providers
- Unified interface for heterogeneous services

## Development

ProviderKit uses clicommands for the CLI. See `docs/` for project rules and guidelines.

