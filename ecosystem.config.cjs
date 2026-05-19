/** PM2: pm2 start ecosystem.config.cjs */
module.exports = {
  apps: [
    {
      name: 'magas21-bot',
      script: 'bot_csv.py',
      // На Linux VPS: python3. На Windows: python или путь к venv\Scripts\python.exe
      interpreter: process.env.PM2_PYTHON || 'python3',
      cwd: __dirname,
      instances: 1,
      autorestart: true,
      watch: false,
      max_restarts: 15,
      min_uptime: '10s',
      error_file: './logs/err.log',
      out_file: './logs/out.log',
      merge_logs: true,
      time: true,
    },
  ],
};
