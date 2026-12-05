"""Pydantic Schema：API 请求/响应的数据契约。

与 models/（ORM，管数据库）分离：ORM 模型不直接暴露给前端，
每个接口显式定义 XxxCreate / XxxUpdate / XxxRead，防止字段泄漏与过度提交。
时间字段统一使用 common.LocalDatetime（naive 本地时间，自动剥离时区后缀）。
"""
