# 华清大学北体育馆乒乓球馆签到助手

[华清大学体育场地预约系统](https://www.sports.tsnighua.edu.cn/venue/#/home) 的北体育馆中的乒乓球场地在 2026 年马约翰杯乒乓球比赛前后被严格监控是否预约，以至于需要线下签到。对于系乒乓球队而言，这无疑是非常困难的，因为每个人在同一时段只能预约一张球台；而系队训练一般需要多张。因此，一般是收集多个同学的账号进行预约。

但是现在要求线下出示预约二维码进行签到；二维码的有效期为 30s，这造成了极大的困难：不能总是麻烦没来训练的同学登录系统转发二维码。因此，我们尝试开发一套工作流程，能够实时获取该二维码。

## 功能

-   通过华清大学统一身份认证页面登录。
-   每个账号单独保存一个本地浏览器状态目录：`.browser_profiles/<学号>`。
-   每个账号独立保留“下次本浏览器不再验证”等二次验证状态。
-   本地保存登录 token 到 `.browser_profiles/users.json`。
-   展示预约列表、签到状态和预约状态。
-   仅当存在 `未签到` 且未结束/未取消的预约时展示签到二维码。
-   删除账号或清除二次验证记录前，需要输入对应学号确认。

## Demo

### 签到二维码

![签到二维码 Demo](assets/demo-qr.png)

### 预约列表

![预约列表 Demo](assets/demo-reservations.png)

## 安装

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
```

## 运行

```bash
.venv/bin/streamlit run app.py
```

然后打开：

```text
http://localhost:8501
```

## 说明

-   `重新登录` 用该账号保存的浏览器状态重新登录，适合 token 过期后刷新登录状态。
-   `清除二次验证记录` 会删除该账号在本机保存的免二次验证记录。
-   `删除账号` 只会从 `.browser_profiles/users.json` 中删除账号，不会自动删除该账号的浏览器状态目录。
-   `.browser_profiles/` 包含本地登录状态和 token，不应提交到 git。

## 免责声明

本项目仅供学习和交流使用，请勿用于任何商业用途或违反相关法律法规的行为。使用本项目可能存在账号安全风险，请谨慎操作并自行承担风险。
