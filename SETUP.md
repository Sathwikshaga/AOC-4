# Setup Instructions

## Prerequisites
Before running the script, you need to install the required dependencies:

```bash
pip install pdfplumber openai python-dotenv
```

## Configuration

### 1. Create `.env` file
Copy the `.env.example` file to `.env`:
```bash
cp .env.example .env
```

### 2. Add your OpenAI API key
Edit the `.env` file and replace `your-api-key-here` with your actual OpenAI API key:
```
OPENAI_API_KEY=sk-proj-your-actual-api-key-here
```

### 3. Update paths in `config.py`
Edit `config.py` and update the paths to match your system:
```python
FOLDER_PATH = r"path/to/your/pdf/folder"
OUTPUT_FILE = r"path/to/output/file.json"
```

## Security Notes
- Never commit the `.env` file to version control (it's in `.gitignore`)
- Keep your API key confidential
- The script will raise an error if `OPENAI_API_KEY` is not set

## Running the script
```bash
python AOC4Extraction.py
```
