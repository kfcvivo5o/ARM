# 维护者指南 · 程序与活动 PT 发布

## 现在能更新什么

ARM 默认在启动后和每次成功检查约 5 分钟后，读取公开仓库指定分支根目录的 arm-feed.json。请求只带程序版本和缓存标记，无需 GitHub 账号。未绑定时不启动更新计时器，不发送更新请求。网络和托管缓存会影响到达时间。失败时逐级退避至一小时，手动检查仍尊重服务器的重试要求。

程序升级由用户确认。蓝色箭头、气泡底栏和托盘项都指向「设置 → 更新」。仅「前往 GitHub 下载新版」打开相应版本的发布页。不会自动执行下载内容。安装新程序前保留 config.json、data 和自定义 assets，退出 ARM，解压新版到独立目录，再复制这些数据。不要用自己的旧 update-channel.json 覆盖新版。第一次成功启动之前保留旧目录用于回退。

PT 累计栏位置由独立版本号控制。客户端只接受验签通过的矩形配置。图标取框左侧的实测区域，沿用现有多帧确认。不能远程替换代码、OCR 模型、正则表达式或任意文件。数字样式、游戏界面结构或模型变更仍应发程序新版。持有 PT 和累计 PT 始终分开。近期版本缓存在 data/updates/state.json，主动回退会暂停自动应用被撤销的同版规则。需要重新启用时点「应用 PT」。

## 首次绑定

1. 使用干净的源码副本。解压后进入包含 run.py 的 ARM 目录，这一层的文件才是仓库根目录。勿上传自用版或本机运行目录。先核实公开代码范围和许可证。
2. 建立公开仓库并确认实际分支。下面的 Example/ARM 是占位值，必须替换。命令只生成本地文件，不会推送。使用安装了 requirements.txt 依赖的 Python 3.12。
3. 私钥放在仓库、共享目录和发布目录以外。首次运行时在本地终端输入两次独立口令，保存好加密私钥的离线备份和口令。避免在聊天、命令行参数或日志里填写口令。若私钥丢失，只能通过另发可信程序包更换公钥。

~~~powershell
$key = Join-Path $env:LOCALAPPDATA 'ARM-Publisher\release.pem'
python tools/release.py bind Example/ARM --branch main --key $key --summary "ARM 首次发布"
python tools/release.py verify
~~~

4. 上传根目录的干净源码，包括 update-channel.json、arm-feed.json 和 .github。前者只含仓库名、分支与公钥，后者含签名。不要提交 release.pem。必须在绑定后再打第一个面向用户的源码包。未绑定版不能自行猜测更新源。
5. 为程序创建与版本一致的 GitHub Release，例如 v1.0.0。下载包应包含上一步生成的公开配置。不要把签名私钥交给仓库或 CI。首次上线用实际发布文件和匿名网络验证「立即检查」。

## 活动刚开服

先核对多张活动地图与商店反例。默认累计栏按 1280 × 720 原图取左、上、右、下坐标，右边界和下边界不含在内。演示命令写的是内置位置，实际操作请换成实测值和递增的资源版本。识别正常时无需每场活动强制发版。

~~~powershell
python tools/release.py sign --pt 2 --box 1140 103 1279 136 --summary "调整活动地图累计 PT 区域" --key $key
python tools/release.py verify
~~~

先做脱敏样本回放，再只提交新 arm-feed.json 至已绑定分支。规则错误时将上次正确坐标作为更高的 PT 版本重新签发。直接回退 Git 提交可能被客户端的版本检查拒绝。全程不需要让用户重新下载 ARM。

## 程序更新

更新 collector/updates.py 中的 VERSION。跑完单元测试和两项界面测试，准备对应版本的源码和 Release。确认发布页可访问后再投放新清单。发布脚本从上一次可信清单继承 PT 规则，勿在多个旧目录并行签发。

~~~powershell
python tools/release.py sign --app 1.0.1 --summary "修复已确认的问题" --key $key
python tools/release.py verify
~~~

复制或派生项目请建立自己的更新源和签名密钥，避免把用户引向上游的更新。未准备好时将 update-channel.json 中 repository 和 public_key 置空。
