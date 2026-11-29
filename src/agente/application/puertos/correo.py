"""Puerto del correo (RF04, canal opcional)."""

from __future__ import annotations

from collections.abc import Callable

# enviar(destinatario, asunto, cuerpo); lanza una excepción si falla.
Enviador = Callable[[str, str, str], None]
