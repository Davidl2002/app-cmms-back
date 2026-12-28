import re
import uuid
from datetime import datetime, timezone
from typing import BinaryIO, Literal

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import settings

EvidencePrefix = Literal["ot", "bitacora", "tareas"]


class StorageService:
    """Cliente S3 / MinIO para almacenamiento seguro de evidencias con claves relativas."""

    def __init__(self) -> None:
        self.bucket = settings.S3_BUCKET
        self.default_expires = settings.S3_PRESIGNED_EXPIRES_SECONDS
        s3_cfg = Config(signature_version="s3v4")
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION,
            config=s3_cfg,
        )
        public_endpoint = (settings.S3_PUBLIC_ENDPOINT or settings.S3_ENDPOINT).strip()
        self._public_client = (
            self._client
            if public_endpoint == settings.S3_ENDPOINT
            else boto3.client(
                "s3",
                endpoint_url=public_endpoint,
                aws_access_key_id=settings.S3_ACCESS_KEY,
                aws_secret_access_key=settings.S3_SECRET_KEY,
                region_name=settings.S3_REGION,
                config=s3_cfg,
            )
        )

    def check_connection(self) -> bool:
        """Verifica acceso al servidor MinIO/S3 y existencia del bucket configurado."""
        self._client.head_bucket(Bucket=self.bucket)
        return True

    def ensure_bucket_exists(self) -> None:
        """Crea el bucket si aún no existe en el entorno local."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self.bucket)

    @staticmethod
    def _sanitize_filename(filename: str) -> str:
        clean = re.sub(r"[^A-Za-z0-9._-]", "_", filename or "evidencia.jpg")
        return clean[-80:]

    def build_object_key(self, prefix: EvidencePrefix, filename: str) -> str:
        """Construye una clave relativa organizada por prefijo y año/mes."""
        now = datetime.now(timezone.utc)
        safe_name = self._sanitize_filename(filename)
        unique_id = uuid.uuid4().hex[:12]
        return f"{prefix}/{now:%Y}/{now:%m}/{unique_id}_{safe_name}"

    def upload_file(
        self,
        file_obj: BinaryIO,
        filename: str,
        prefix: EvidencePrefix,
        content_type: str = "application/octet-stream",
    ) -> str:
        """Sube el archivo a MinIO/S3 y devuelve únicamente la clave relativa para PostgreSQL."""
        object_key = self.build_object_key(prefix=prefix, filename=filename)
        self._client.upload_fileobj(
            Fileobj=file_obj,
            Bucket=self.bucket,
            Key=object_key,
            ExtraArgs={"ContentType": content_type},
        )
        return object_key

    def generate_presigned_url(self, object_key: str, expires_in: int | None = None) -> str:
        """Genera una URL firmada temporal para visualización segura desde el frontend."""
        return self._public_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": object_key},
            ExpiresIn=expires_in or self.default_expires,
        )

    def get_object_response(self, object_key: str):
        """Obtiene el objeto completo desde MinIO/S3 (incluye Body y ContentType)."""
        return self._client.get_object(Bucket=self.bucket, Key=object_key)

    def download_bytes(self, object_key: str) -> bytes:
        """Descarga los bytes de un objeto (útil para incrustar fotos en reportes PDF/Excel)."""
        response = self._client.get_object(Bucket=self.bucket, Key=object_key)
        return response["Body"].read()

    def delete_file(self, object_key: str) -> None:
        """Elimina un objeto de MinIO/S3 a partir de su clave relativa."""
        try:
            self._client.delete_object(Bucket=self.bucket, Key=object_key)
        except (ClientError, BotoCoreError):
            raise


storage_service = StorageService()
