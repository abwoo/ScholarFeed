"""Plugin endpoints: full CRUD for the settings "插件" entry.

- GET /plugins — installed list, each with enabled flag, connection
  status and a Chinese status reason. Never echoes a key.
- POST /plugins — install: {"builtin_id": "exa"} installs a catalogue
  entry, or a custom plugin {"name", "type", "entry_url", ...}.
  Optional "api_key" is stored in process memory only (see
  plugins/store.py) and never returned. 409 on duplicate id.
- DELETE /plugins/{id} — uninstall (builtin or custom). 404 when absent.
- POST /plugins/{id}/enable | /disable — toggle use. Enabling an
  unconnected plugin still succeeds; its status_reason says why it
  cannot actually run yet (no key / no vault).
- POST /plugins/{id}/disconnect — forget the stored key (and nothing
  else). DELETE is the full removal.
- POST /plugins/{id}/config — non-secret config, e.g. Obsidian vault
  name, Zotero user id. Only the catalogue's config_keys are kept.
- GET /plugins/{id} — one plugin.

No plugin here executes arbitrary third-party code: a custom plugin is
only a name + type + entry address in the same record shape as the
builtins. There is no app-store / code-loading mechanism.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from plugins import store

router = APIRouter()


class PluginCreate(BaseModel):
    builtin_id: str | None = None
    id: str | None = None
    name: str | None = None
    description: str = ""
    type: str | None = Field(default=None, alias="type")
    capabilities: list[str] = []
    auth: str = "api_key"
    entry_url: str | None = None
    api_key: str | None = None
    config: dict = {}

    model_config = {"populate_by_name": True}


class PluginConfig(BaseModel):
    config: dict = {}


def _public_or_404(plugin_id: str) -> dict:
    rec = store.get_plugin(plugin_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"插件 {plugin_id} 未安装")
    return store.public_record(rec)


@router.get("/")
def list_plugins():
    """Installed plugins with enabled flag + connection status."""
    return {"plugins": [store.public_record(r) for r in store.list_plugins()]}


@router.get("/{plugin_id}")
def get_one_plugin(plugin_id: str):
    return _public_or_404(plugin_id)


@router.post("/", status_code=201)
def create_plugin(body: PluginCreate):
    """Install from the builtin catalogue or add a custom plugin.

    Builtin: {"builtin_id": "exa"} (or {"id": "exa"} when it matches a
    catalogue entry). Custom: {"name", "type", "entry_url"} are required;
    "id" defaults to a slug of the name. "api_key", when given, is stored
    in process memory only and never appears in any response.
    """
    builtin_id = body.builtin_id or None
    if builtin_id is None and body.id:
        # {"id": "exa"} installs the builtin; a non-catalogue id falls
        # through to the custom path below.
        from plugins.registry import builtin_by_id
        if builtin_by_id(body.id) is not None:
            builtin_id = body.id
    if builtin_id:
        rec = store.install_builtin(builtin_id)
        if rec is None:
            raise HTTPException(status_code=404,
                                detail=f"内置插件 {builtin_id} 不在清单里")
        if body.api_key:
            store.set_key(builtin_id, body.api_key)
        if body.config:
            store.set_config(builtin_id, body.config)
        return store.public_record(store.get_plugin(builtin_id))  # type: ignore[arg-type]
    # Custom plugin.
    if not (body.name or "").strip():
        raise HTTPException(status_code=400, detail="自定义插件需要填写名字")
    if not (body.type or "").strip():
        raise HTTPException(status_code=400, detail="自定义插件需要填写类型")
    if not (body.entry_url or "").strip():
        raise HTTPException(status_code=400, detail="自定义插件需要填写入口地址")
    plugin_id = (body.id or body.name or "").strip()
    try:
        rec = store.add_custom(plugin_id=plugin_id, name=body.name.strip(),
                               plugin_type=body.type.strip(),
                               entry_url=body.entry_url.strip(),
                               description=body.description,
                               capabilities=body.capabilities,
                               auth=body.auth)
    except KeyError:
        raise HTTPException(status_code=409, detail="该插件已安装")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if body.api_key:
        store.set_key(rec["id"], body.api_key)
    if body.config:
        store.set_config(rec["id"], body.config)
    return store.public_record(store.get_plugin(rec["id"]))  # type: ignore[arg-type]


@router.delete("/{plugin_id}")
def delete_plugin(plugin_id: str):
    if not store.remove_plugin(plugin_id):
        raise HTTPException(status_code=404, detail=f"插件 {plugin_id} 未安装")
    return {"deleted": plugin_id}


@router.post("/{plugin_id}/enable")
def enable_plugin(plugin_id: str):
    rec = store.set_enabled(plugin_id, True)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"插件 {plugin_id} 未安装")
    return store.public_record(rec)


@router.post("/{plugin_id}/disable")
def disable_plugin(plugin_id: str):
    rec = store.set_enabled(plugin_id, False)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"插件 {plugin_id} 未安装")
    return store.public_record(rec)


@router.post("/{plugin_id}/disconnect")
def disconnect_plugin(plugin_id: str):
    """Forget the stored key. The plugin stays installed (and enabled);
    its status flips to 未连接 until a key is pasted again. A key set
    as a deployer env var is not cleared by this endpoint."""
    rec = store.get_plugin(plugin_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"插件 {plugin_id} 未安装")
    store.clear_key(plugin_id)
    return store.public_record(store.get_plugin(plugin_id))  # type: ignore[arg-type]


@router.post("/{plugin_id}/config")
def configure_plugin(plugin_id: str, body: PluginConfig):
    rec = store.set_config(plugin_id, body.config)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"插件 {plugin_id} 未安装")
    return store.public_record(rec)
