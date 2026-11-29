import ipaddress
import socket
from urllib.parse import urlsplit


class URLResolutionError(Exception):
    pass


def validate_url(url):
    if not isinstance(url, str):
        raise ValueError("La URL debe ser un texto.")
    normalized = url.strip()
    try:
        parsed = urlsplit(normalized)
        port = parsed.port
    except ValueError as error:
        raise ValueError("La URL tiene una estructura inválida.") from error
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("La URL debe ser HTTP o HTTPS y tener un dominio válido.")
    if parsed.username or parsed.password:
        raise ValueError("No se aceptan credenciales dentro de la URL.")
    if port not in (None, 80, 443):
        raise ValueError("Solo se aceptan puertos HTTP/HTTPS estándar.")
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(
        (".localhost", ".local", ".internal")
    ):
        raise ValueError("No se aceptan dominios locales.")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return normalized
    if not address.is_global:
        raise ValueError("No se aceptan direcciones IP privadas o reservadas.")
    return normalized


def validate_public_dns(url):
    hostname = urlsplit(validate_url(url)).hostname
    try:
        addresses = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except OSError as error:
        raise URLResolutionError(f"No se pudo resolver el dominio {hostname}: {error}") from error
    if not addresses:
        raise URLResolutionError(f"El dominio {hostname} no devolvió direcciones IP.")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise URLResolutionError(f"El dominio {hostname} resuelve a una IP privada o reservada.")
