"""Pydantic Schema：API 请求/响应的数据契约。

与 models/（ORM，管数据库）分离：ORM 模型不直接暴露给前端，
每个接口显式定义 XxxCreate / XxxUpdate / XxxRead，防止字段泄漏与过度提交。
"""
