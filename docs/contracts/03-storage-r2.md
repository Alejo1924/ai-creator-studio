# Contrato: Storage R2 (`core/storage`) y Media (`core/media`)

## Storage
```python
class Storage(Protocol):
    def put(self, key: str, data: bytes | BinaryIO, content_type: str) -> None
    def move(self, src_key: str, dst_key: str) -> None      # copy + delete
    def presigned_get(self, key: str, expires_s: int = 300) -> str
    def exists(self, key: str) -> bool
```
- Implementaciones: `R2Storage` (boto3, endpoint `https://<R2_ACCOUNT_ID>.r2.cloudflarestorage.com`, región `auto`) y `MemoryStorage`/moto para tests.
- Claves: `pending/<job_id>/<asset_id>.<ext>` → `approved/...` | `rejected/...`. Solo cambia el prefijo.
- **Privacidad (§7.8):** bucket privado; solo URLs prefirmadas de corta duración (máx. 300 s) para el panel; prohibido dominio público, `public-read` y r2.dev. No existe función para generar URLs públicas.
- `move(pending→approved)` solo la invoca el servicio de revisión tras `assert_can_approve` (ver contrato 01).
- Los logs nunca imprimen credenciales ni URLs prefirmadas.

## Media (`core/media`, studio-media)
```python
def apply_watermark(src: Path, dst: Path, text: str = "AI generated") -> Path       # ffmpeg drawtext, respaldo
def has_watermark(path: Path) -> bool                                               # marca/metadato escrito por el sistema
def last_frame(video: Path, out_png: Path) -> Path
def concat(clips: list[Path], dst: Path, *, xfade_s: float = 0.0) -> Path
```
- Tras cualquier paso que genere un asset final (incluido `concat`), se garantiza watermark; `watermark_applied=true` solo lo fija esta capa.
