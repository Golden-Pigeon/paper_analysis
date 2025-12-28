# Paper Analysis

一个多模态论文报告生成器：解析 PDF（表格、图片）、规划图表、绘制 matplotlib/TikZ 图、生成 LaTeX 报告并编译为 PDF，提供 Flask API 与 Vue 前端便捷使用。

## 安装依赖

```bash
# Python 后端
uv sync  # 或 pip install -r requirements.txt （如无 uv）

# 前端
cd frontend
npm install
```

### 配置文件

```bash
cp config/models.json.example config/models.json
```

填入各模型的 `api_key`（如使用 OpenAI 则填入官方 key；使用本地 Qwen 则填本地服务的 key；使用 Gemini 填 Google API key），必要时调整 `base_url` 与 `provider`（openai/google）。

## 开发环境运行

```bash
# 后端（默认 5002 端口）
python app.py --serve

# 前端（Vite dev server，代理 /api -> http://localhost:5002）
cd frontend
npm run dev

# 浏览器访问
# Vite 默认 http://localhost:5173/
```

可通过环境变量覆盖后端地址：`VITE_API_BASE=http://localhost:5002 npm run dev`。

## 生产构建与运行

```bash
# 构建前端静态资源
cd frontend
npm run build  # 输出到 frontend/dist

# 启动后端（会自动优先服务 frontend/dist 静态文件）
cd ..
python app.py --serve --host 0.0.0.0 --port 5002
```

如需前后端分离部署，可将 `frontend/dist` 部署到任意静态服务器，并设置 `VITE_API_BASE=https://your-api-host` 在构建时写入前端请求地址。

## 说明
- 后端命令行也支持直接处理 PDF：`python app.py --pdf your.pdf --tikz`。
- 模型和调用端点在 `config/models.json` 中配置。

## Credit
本项目由 codex 提供辅助开发。
