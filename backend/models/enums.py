"""Shared business vocabulary stored as values, not Python member names."""

from enum import Enum


class Role(str, Enum):
    COMPANY_LEADER = "company_leader"
    AI_EXPERT = "ai_expert"
    AI_GENERALIST = "ai_generalist"


class CustomerType(str, Enum):
    AGENT = "代理商"
    BUSINESS = "B端"
    GOVERNMENT = "G端"
    CHANNEL = "渠道"
    CONSUMER = "C端"


class SourceChannel(str, Enum):
    PHONE = "电话"
    WECHAT = "微信"
    EMAIL = "邮件"
    VISIT = "拜访"
    ONLINE_MEETING = "线上会议"
    EXHIBITION = "展会"
    REFERRAL = "推荐"
    OFFICIAL = "官方"
    RESOURCE = "资源"
    OTHER = "其他"


class CustomerStage(str, Enum):
    INITIAL_CONTACT = "初次接触"
    REQUIREMENTS = "需求沟通"
    PROPOSAL = "解决方案"
    NEGOTIATION = "谈判跟进"
    SIGNED = "签署协议"
    DELIVERY = "FDE交付"
    ON_HOLD = "搁置"


OPPORTUNITY_STAGES = (CustomerStage.INITIAL_CONTACT, CustomerStage.REQUIREMENTS,
                      CustomerStage.PROPOSAL, CustomerStage.NEGOTIATION, CustomerStage.SIGNED)
SIGNED_STAGES = (CustomerStage.SIGNED, CustomerStage.DELIVERY)
TERMINAL_STAGES = (CustomerStage.DELIVERY, CustomerStage.ON_HOLD)


class Board(str, Enum):
    OPPORTUNITY = "opportunity"
    DELIVERY = "delivery"
    ON_HOLD = "on_hold"


BOARD_STAGES = {Board.OPPORTUNITY: OPPORTUNITY_STAGES, Board.DELIVERY: (CustomerStage.DELIVERY,),
                Board.ON_HOLD: (CustomerStage.ON_HOLD,)}


class DeliveryStatus(str, Enum):
    IN_PROGRESS = "正在交付"
    COMPLETE = "交付完成"


class HighPriorityTag(str, Enum):
    FAST = "快速成交"
    MAJOR = "金额重大"
    SHOWCASE = "行业示范"
    SPECIAL = "特殊重点"
    CUSTOM = "自定义"


class Priority(str, Enum):
    HIGH = "高"
    MEDIUM = "中"
    LOW = "低"


class FollowupMethod(str, Enum):
    ONLINE_MEETING = "线上会议"
    VISIT = "拜访"
    INBOUND_VISIT = "来访"
    WECHAT = "微信"
    PHONE = "电话"
    EMAIL = "邮件"


class FollowupResult(str, Enum):
    INTERESTED = "有意向"
    SUBSTANTIVE_DISCUSSION = "实质性洽谈"
    FOLLOW_UP_NEEDED = "需再跟进"
    NOT_INTERESTED = "暂无意向"
    WON = "成交"
    ON_HOLD = "搁置"
    LOST = "流失"
