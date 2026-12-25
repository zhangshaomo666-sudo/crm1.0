"""Shared business vocabulary stored as values, not Python member names."""

from enum import Enum


class Role(str, Enum):
    DECISION_MAKER = "decision_maker"
    COMPANY_LEADER = "company_leader"
    DEPARTMENT_MANAGER = "department_manager"
    SALESPERSON = "salesperson"
    PRESALES_SUPPORT = "presales_support"
    MARKETING = "marketing"
    SYSTEM_ADMIN = "system_admin"


class CustomerType(str, Enum):
    AGENT = "代理"
    PROJECT = "项目"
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
    PROPOSAL = "方案报价"
    NEGOTIATION = "谈判跟进"
    COOPERATION_DETAILS = "合作细节"
    WON = "成交"
    ON_HOLD = "搁置"
    LOST = "流失"


TERMINAL_STAGES = (CustomerStage.WON, CustomerStage.ON_HOLD, CustomerStage.LOST)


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
