# Деплой на VPS с PM2

Бот: `bot_csv.py`. Репозиторий: https://github.com/ByredHub/magas21

## 1. Сервер (Ubuntu 22/24)

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip

# Node.js + PM2 (PM2 — менеджер процессов, удобен для автозапуска)
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
sudo npm install -g pm2
```

## 2. Клонирование и окружение

```bash
cd ~
git clone https://github.com/ByredHub/magas21.git
cd magas21

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

mkdir -p logs
cp .env.example .env
nano .env   # TELEGRAM_BOT_TOKEN, ADMIN_IDS и при необходимости Google credentials
```

Файлы `pending.json` и `approved.json` создадутся сами при первом запуске (пустые списки).

Если нужна запись в Google Sheets — положи `credentials.json` в корень проекта (не коммить в git).

## 3. Запуск через PM2

```bash
cd ~/magas21
source venv/bin/activate

# Указать Python из venv для PM2
export PM2_PYTHON="$HOME/magas21/venv/bin/python"
pm2 start ecosystem.config.cjs
pm2 save
pm2 startup   # выполни команду, которую выведет pm2 startup (sudo ...)
```

## 4. Полезные команды

```bash
pm2 status
pm2 logs magas21-bot
pm2 restart magas21-bot
pm2 stop magas21-bot
```

## 5. Обновление после git push

```bash
cd ~/magas21
git pull
source venv/bin/activate
pip install -r requirements.txt
pm2 restart magas21-bot
```

## Windows (локально / свой ПК)

```powershell
cd C:\path\to\magas21
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
npm install -g pm2
$env:PM2_PYTHON = ".\venv\Scripts\python.exe"
pm2 start ecosystem.config.cjs
pm2 save
```
