"""ホストの網を変えず、G9の隔離コンテナの外向き経路だけを閉じる。"""
import ipaddress
import re


WAIT_NETWORK = 'while [ ! -f /tmp/g9-network-ready ]; do sleep 0.1; done; exec "$@"'
IMAGE_COMMANDS = {
    "db": ["docker-entrypoint.sh", "postgres"],
    "redis": ["docker-entrypoint.sh", "redis-server"],
}

# Redisの公式像にあるBusyBoxのipを使う。route getは経路の照会だけで、パケットを送らない。
# サービスはまだ待機中。失敗時は開始の印を置かない。
SEAL_ROUTES = r'''
set -eu
test -z "$(ip -6 route show default)"
ip -4 route del default via "$2"
ip -4 route add "$1/32" via "$2"
test -z "$(ip -4 route show default)"
test -z "$(ip -6 route show default)"
if ip -4 route get 192.0.2.1 >/dev/null 2>&1; then exit 1; fi
if ip -6 route get 2001:db8::1 >/dev/null 2>&1; then exit 1; fi
ip -4 route show
'''


def validate_routes(output, address, subnet):
    """自分の網と、ホスト自身への戻りの経路だけを許す。既定経路も許さない。"""
    expected = {ipaddress.ip_network(subnet), ipaddress.ip_network(address + "/32")}
    try:
        actual = [ipaddress.ip_network(line.split()[0]) for line in output.splitlines() if line.strip()]
    except ValueError as error:
        raise RuntimeError("unexpected routes") from error
    if len(actual) != 2 or set(actual) != expected:
        raise RuntimeError("unexpected routes")


def seal_network(item, project, address, image, helper_name, run):
    """NET_ADMINはこの所有検査を通った名前空間だけ。公開名・host網は受け取らない。"""
    if not re.fullmatch(r"fwguard9-[a-f0-9]{12}", project):
        raise RuntimeError("isolated project required")
    if (item["Config"].get("Labels", {}).get("com.docker.compose.project") != project
            or not re.fullmatch(r"[a-f0-9]{64}", item["Id"])
            or not helper_name.startswith(project + "-route-")):
        raise RuntimeError("container ownership mismatch")
    networks = item["NetworkSettings"]["Networks"]
    if set(networks) != {project + "_default"} or item["HostConfig"].get("Dns") != ["127.0.0.1"]:
        raise RuntimeError("unexpected network or external DNS")
    endpoint = next(iter(networks.values()))
    subnet = ipaddress.ip_network(f'{endpoint["IPAddress"]}/{endpoint["IPPrefixLen"]}', strict=False)
    gateway = ipaddress.ip_address(endpoint["Gateway"])
    host = ipaddress.ip_address(address)
    if (gateway not in subnet or host.version != 4 or host.is_loopback or host in subnet
            or endpoint.get("GlobalIPv6Address")):
        raise RuntimeError("unexpected network addresses")
    output = run([
        "docker", "run", "--rm", "--pull", "never", "--name", helper_name,
        "--label", "formwork.guard9.project=" + project,
        "--network", "container:" + item["Id"], "--user", "0", "--read-only",
        "--cap-drop", "ALL", "--cap-add", "NET_ADMIN", "--security-opt", "no-new-privileges",
        "--entrypoint", "sh", image, "-ec", SEAL_ROUTES, "guard9", str(host), str(gateway),
    ])
    validate_routes(output, address, str(subnet))
    return {"routes": output.splitlines(), "dns_forwarders": ["127.0.0.1"],
            "ipv4_default_absent": True, "ipv6_default_absent": True,
            "external_route_lookup_rejected": True}
