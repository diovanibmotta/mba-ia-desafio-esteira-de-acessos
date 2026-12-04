"""Plugin de auditoria: grava na trilha cada consulta que o agente faz ao diretório (MCP)."""

from google.adk.plugins.base_plugin import BasePlugin

from esteira import store


class PluginAuditoria(BasePlugin):
    def __init__(self) -> None:
        super().__init__(name="auditoria")

    async def after_tool_callback(self, *, tool, tool_args, tool_context, result):
        if tool.name == "set_model_response":  # ferramenta interna do ADK para a saída estruturada
            return None
        store.trilha_add(tool_context.session.id, "consulta_diretorio", ferramenta=tool.name, argumentos=tool_args)
        return None
