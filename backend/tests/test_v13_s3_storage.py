"""真实 S3 API 语义测试（moto 模拟 S3，非 HTTP Mock）。

覆盖：上传/读取/大小/存在/删除、对象不存在与存储不可用的错误分类。
真实 S3/MinIO 环境未接入时，本文件是 CI 内的 S3 语义回归；生产级真实
对象存储验证需另有 STORAGE_BACKEND=s3 的集成环境（见 v1.3 报告）。
"""
import boto3
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from moto import mock_aws

from app.core.config import settings
from app.services.storage import (
    S3Storage, StorageNotFound, StorageUnavailable, _raise_s3_error,
)


@pytest.fixture()
def s3_backend(monkeypatch):
    with mock_aws():
        monkeypatch.setattr(settings, "S3_BUCKET", "zhuxu-test")
        monkeypatch.setattr(settings, "S3_ENDPOINT", "")
        monkeypatch.setattr(settings, "S3_ACCESS_KEY", "test")
        monkeypatch.setattr(settings, "S3_SECRET_KEY", "test")
        monkeypatch.setattr(settings, "S3_REGION", "us-east-1")
        monkeypatch.setattr(settings, "S3_SERVER_SIDE_ENCRYPTION", "")
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="zhuxu-test")
        yield S3Storage()


def test_s3_roundtrip_and_metadata(s3_backend):
    rel, digest = s3_backend.save(b"%PDF-1.4\ns3\n", "图纸.pdf", "attachments/abcd1234")
    assert rel.startswith("attachments/abcd1234/") and rel.endswith(".pdf")
    assert s3_backend.exists(rel)
    assert s3_backend.read(rel) == b"%PDF-1.4\ns3\n"
    assert s3_backend.size(rel) == 12
    head = s3_backend.client.head_object(Bucket="zhuxu-test", Key=rel)
    assert head["Metadata"]["sha256"] == digest
    assert head["ContentType"] == "application/pdf"
    s3_backend.delete(rel)
    assert not s3_backend.exists(rel)
    # S3 语义：删除不存在的对象是幂等的。
    s3_backend.delete(rel)


def test_s3_missing_object_is_not_found(s3_backend):
    with pytest.raises(StorageNotFound):
        s3_backend.read("attachments/abcd1234/missing.pdf")
    with pytest.raises(StorageNotFound):
        s3_backend.size("attachments/abcd1234/missing.pdf")
    assert s3_backend.exists("attachments/abcd1234/missing.pdf") is False


def test_s3_credential_and_network_errors_are_unavailable(s3_backend, monkeypatch):
    def denied(*args, **kwargs):
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"}},
                          "GetObject")

    monkeypatch.setattr(s3_backend.client, "get_object", denied)
    with pytest.raises(StorageUnavailable):
        s3_backend.read("attachments/abcd1234/a.pdf")

    def disconnected(*args, **kwargs):
        raise EndpointConnectionError(endpoint_url="http://s3.invalid")

    monkeypatch.setattr(s3_backend.client, "head_object", disconnected)
    with pytest.raises(StorageUnavailable):
        s3_backend.exists("attachments/abcd1234/a.pdf")
    with pytest.raises(StorageUnavailable):
        s3_backend.size("attachments/abcd1234/a.pdf")


def test_error_classifier_does_not_mask_unknown_errors():
    with pytest.raises(StorageUnavailable):
        _raise_s3_error(RuntimeError("boom"), "x")
    with pytest.raises(StorageNotFound):
        _raise_s3_error(ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject"), "x")


def test_s3_save_network_and_503_errors_are_unavailable(s3_backend, monkeypatch):
    """上传路径上的网络中断与 503 必须映射为 503 语义，绝不能泄漏成 500。"""
    def disconnected(*args, **kwargs):
        raise EndpointConnectionError(endpoint_url="http://127.0.0.1:9000")

    monkeypatch.setattr(s3_backend.client, "put_object", disconnected)
    with pytest.raises(StorageUnavailable):
        s3_backend.save(b"%PDF-1.4\nnet\n", "net.pdf", "attachments/abcd1234")

    def unavailable(*args, **kwargs):
        raise ClientError({"Error": {"Code": "ServiceUnavailable", "Message": "503"}},
                          "PutObject")

    monkeypatch.setattr(s3_backend.client, "put_object", unavailable)
    with pytest.raises(StorageUnavailable):
        s3_backend.save(b"%PDF-1.4\n503\n", "busy.pdf", "attachments/abcd1234")


def test_s3_list_objects_failure_is_unavailable(s3_backend, monkeypatch):
    """巡检列对象失败必须走 503 语义，不能中断为 500 或误报“无孤儿”。"""
    def disconnected(*args, **kwargs):
        raise EndpointConnectionError(endpoint_url="http://127.0.0.1:9000")

    monkeypatch.setattr(s3_backend.client, "list_objects_v2", disconnected)
    with pytest.raises(StorageUnavailable):
        list(s3_backend.iter_files())
