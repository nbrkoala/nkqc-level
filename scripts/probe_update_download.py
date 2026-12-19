import tempfile
from pathlib import Path

from nkqctone import updates

release = updates.latest_release()
anexo = updates.installer_asset(release)
print("release:", release["version"], "| anexo:", anexo["name"] if anexo else None)
if anexo:
    destino = Path(tempfile.gettempdir()) / anexo["name"]
    vistos = []
    baixado = updates.download(anexo["url"], destino, progresso=vistos.append)
    print(
        "baixado:", baixado.name,
        "| bytes:", baixado.stat().st_size,
        "| esperado:", anexo["size"],
        "| bate:", baixado.stat().st_size == anexo["size"],
    )
    print("progresso final:", round(vistos[-1], 1) if vistos else None)
