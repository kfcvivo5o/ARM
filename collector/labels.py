"""Labels for the resource bubble and task history. Never show internal IDs."""
import re

PAGES = {
    "main": "主界面", "main_white": "主界面", "campaign_menu": "出击",
    "campaign": "主线", "fleet": "编队", "unknown": "未知",
    "exercise": "演习", "daily": "每日挑战", "event": "活动选关",
    "sp": "特别关卡", "coalition": "联合作战", "os": "大世界",
    "archives": "作战档案", "reward": "奖励", "mission": "任务",
    "guild": "大舰队", "commission": "委托", "tactical": "战术学院",
    "battle_pass": "世界巡游", "event_list": "活动汇总", "raid": "共斗活动",
    "dock": "船坞", "research": "科研", "shipyard": "开发船坞",
    "meta": "信标", "storage": "仓库", "reshmenu": "科研大厅",
    "dormmenu": "生活区", "dorm": "后宅", "meowfficer": "指挥喵",
    "academy": "学院", "private_quarters": "宿舍计划",
    "island": "岛屿", "island_shop": "岛屿商店", "island_map": "岛屿地图",
    "island_season": "岛屿开发计划", "island_technology": "岛屿科技",
    "island_phone": "岛屿手机", "island_order": "岛屿订单",
    "island_transport": "岛屿货运", "island_storage": "岛屿仓库",
    "island_manage": "岛屿管理", "game_room": "游戏屋",
    "shop": "商店", "munitions": "军需商店", "supply_pack": "补给包",
    "build": "建造", "mail": "邮件", "channel": "频道",
    "rpg_stage": "冒险关卡", "rpg_story": "冒险剧情", "rpg_city": "冒险城镇",
    "hospital": "深谷来信",
}

TASKS = {
    "Alas": "脚本设置", "General": "通用设置", "Restart": "重启游戏",
    "Main": "主线推图", "Main2": "主线图二", "Main3": "主线图三",
    "GemsFarming": "刷紧急委托", "EventGeneral": "活动设置", "Event": "活动图",
    "Event2": "活动图二", "Raid": "共斗活动", "Hospital": "深谷来信",
    "Coalition": "联合作战", "EventShop": "活动商店", "WarArchives": "作战档案",
    "EventA": "活动图A", "EventB": "活动图B", "EventC": "活动图C", "EventD": "活动图D",
    "EventSp": "活动图SP", "RaidDaily": "共斗每日", "CoalitionSp": "联合作战SP",
    "Commission": "委托", "Tactical": "战术学院", "Research": "科研",
    "Dorm": "后宅", "Meowfficer": "指挥喵", "Guild": "大舰队", "Reward": "领取奖励",
    "Awaken": "认知觉醒", "Daily": "每日任务", "Hard": "困难图", "Exercise": "演习",
    "ShopFrequent": "通用商店", "ShopOnce": "其他商店", "Shipyard": "开发船坞",
    "Gacha": "每日建造", "Freebies": "免费领取", "Minigame": "小游戏",
    "PrivateQuarters": "宿舍计划", "OpsiGeneral": "大世界设置",
    "OpsiAshBeacon": "信标", "OpsiAshAssist": "信标支援", "OpsiExplore": "大世界开荒",
    "OpsiShop": "大世界商店", "OpsiVoucher": "兑换商店", "OpsiDaily": "大世界每日",
    "OpsiObscure": "隐藏海域", "OpsiAbyssal": "深渊海域", "OpsiArchive": "档案坐标",
    "OpsiStronghold": "塞壬要塞", "OpsiMonthBoss": "月度首领",
    "OpsiMeowfficerFarming": "短猫", "OpsiHazard1Leveling": "侵蚀一",
    "OpsiCrossMonth": "跨月每日", "IslandGeneral": "岛屿设置",
    "IslandProduction": "岛屿生产", "IslandOrder": "岛屿订单", "IslandTransport": "货运委托",
    "IslandFreebie": "日常补给", "IslandCollect": "资源采集", "IslandSeasonTask": "开发计划",
    "IslandBusiness": "店铺经营", "Daemon": "半自动点击", "OpsiDaemon": "大世界半自动",
    "EventStory": "活动剧情", "IslandProductionPlanner": "岛屿生产规划",
    "Benchmark": "性能测试", "AzurLaneUncensored": "反和谐", "GameManager": "游戏管理",
    "Build": "建造", "Shop": "商店", "Mission": "每日任务", "DailyMission": "每日任务",
    "Mail": "邮件", "Museum": "博物馆",
}

MAP_PAGES = ("page_event", "page_sp", "page_campaign")
_CODE = re.compile(r"(?:SP[1-9]?|EXTRA|EX|[A-Z]{1,2}[1-9]\d?)")


def campaign_code(line):
    """Read a run, never a list of available stages or an event folder."""
    match = re.search(r'Campaign run:\s*event="([^"]+)",\s*name=["\x27]?([\w-]+)(?=["\x27,\s]|$)', line)
    if not match:
        return ""
    folder, stage = match.groups()
    main = re.fullmatch(r"campaign_(\d+)_(\d+)", stage)
    if main and folder.startswith("campaign_"):
        return f"{main[1]}-{main[2]}"
    code = stage.upper()
    if folder.startswith("event_") and _CODE.fullmatch(code):
        return "EX" if code == "EXTRA" else code
    return ""


def visual_label(scene, selected):
    # Only the selected stage can be abbreviated. A highlighted node is not a run.
    if selected and scene == selected:
        code = scene.split(" ", 1)[0]
        if _CODE.fullmatch(code):
            return code
    return scene


def page_label(page, task):
    return PAGES.get(page.removeprefix("page_"), TASKS.get(task, "未知"))


def history_label(name, stages, start, end):
    label = TASKS.get(name, "其他任务")
    codes = {code for when, code in stages if start <= when < end}
    return next(iter(codes)) if len(codes) == 1 else label

