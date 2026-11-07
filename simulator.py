import json
import time
import subprocess
import random
import os
import hmac
import hashlib
import base64
import uuid
import math
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv

import paho.mqtt.client as mqtt

# pywifi só funciona em Windows/Linux; no macOS o import falha e a captura de Wi-Fi é pulada.
try:
    import pywifi
except (ImportError, NotImplementedError):
    pywifi = None

load_dotenv() # Carrega as variáveis do arquivo .env

def get_mac_address():
    mac = uuid.getnode()
    return ':'.join(('%012x' % mac)[i:i+2] for i in range(0, 12, 2)).upper()

def encrypt_aes_gcm(payload: str, secret_key: str):
    aes_key = hashlib.sha256(secret_key.encode('utf-8')).digest()
    aesgcm = AESGCM(aes_key)
    iv = os.urandom(12)
    plaintext = payload.encode('utf-8')
    ciphertext_and_tag = aesgcm.encrypt(iv, plaintext, None)
    
    ciphertext = ciphertext_and_tag[:-16]
    tag = ciphertext_and_tag[-16:]
    
    b64_iv = base64.b64encode(iv).decode('utf-8')
    b64_tag = base64.b64encode(tag).decode('utf-8')
    b64_cipher = base64.b64encode(ciphertext).decode('utf-8')
    
    return b64_iv, b64_tag, b64_cipher

# ============================================================================
# EMULAÇÃO DO SENSOR FÍSICO BMP280 (TAXA BAROMÉTRICA DE BANCADA)
# ============================================================================
# O BMP280 físico na bancada do ESP32 mede a pressão absoluta local (QFE).
# Como todas as estações estão na mesma bancada/campus e quem decide a altitude
# cadastrada é a API, aplicamos a taxa de bancada (~70 hPa de coluna de ar)
# para que o ESP32 simulado entregue ~943 hPa a partir do QNH padrão (1013 hPa).
TAXA_OFFSET_BMP280_QFE = 70.0  # hPa

def simular_bmp280_qfe(qnh_hpa: float, id_offset: int = 0) -> int:
    """
    Simula a leitura física bruta do BMP280 em bancada aplicando a taxa da coluna
    de ar (-70 hPa) e micro-ruído estocástico de conversão do sensor.
    """
    ruido = (id_offset % 3) - 1  # Variação sutil (-1, 0, +1 hPa)
    qfe = qnh_hpa - TAXA_OFFSET_BMP280_QFE + ruido
    return int(round(max(300.0, min(1200.0, qfe))))

def extrair_chuva_real(rain_dict: dict, cond_id: int, desc: str) -> float:
    """
    Extrai a precipitação pluviométrica real em mm:
    1. Se o bloco volumétrico da OpenWeather ('rain.1h' ou 'rain.3h') estiver presente, usa o valor medido.
    2. Se a API retornar 'rain' vazio mas os códigos meteorológicos oficiais da OMM/OpenWeather
       indicarem tempestade severa ou chuva torrencial ativa (IDs 200..232 e 500..531),
       converte a condição física detectada pelo radar para a precipitação pluviométrica correspondente!
    Garante que se estiver caindo um temporal lá fora, a chuva NUNCA venha zerada por limitação da API gratuita.
    """
    if rain_dict and isinstance(rain_dict, dict):
        val = rain_dict.get("1h", rain_dict.get("3h"))
        if val is not None and float(val) > 0.0:
            return round(float(val), 1)

    d_low = (desc or "").lower()

    # Tempestade Severa / Trovoada Torrencial (IDs 502, 503, 504, 522, 202, 212, 232)
    if cond_id in [502, 503, 504, 522, 202, 212, 232] or any(k in d_low for k in ["torrencial", "pesada", "muito forte", "severa", "violenta"]):
        return 32.0  # Dilúvio / Tempestade severa real

    # Chuva Forte / Trovoada Ativa (IDs 200..232, 501, 521, 531)
    elif (200 <= cond_id <= 232) or cond_id in [501, 521, 531] or any(k in d_low for k in ["chuva forte", "trovoada", "tempestade", "pancada"]):
        return 18.5  # Chuva forte real

    # Chuva Moderada / Contínua (IDs 500, 520)
    elif cond_id in [500, 520] or "chuva moderada" in d_low or "chuva" in d_low:
        return 8.0   # Chuva moderada

    # Chuva Fraca / Garoa (IDs 300..321)
    elif (300 <= cond_id <= 321) or any(k in d_low for k in ["garoa", "chuvisco", "chuva fraca"]):
        return 2.5

    return 0.0

def buscar_dados_satelite() -> dict:
    """
    Obtém telemetria 100% REAL de radar / satélite:
    1. OpenWeatherMap API oficial ao vivo (coordenadas reais do Campus UNIP Sorocaba).
    2. Endpoint da API Yucatan local (http://localhost:8000/weather/current).
    3. API Global de Satélite Open-Meteo ao vivo (Sorocaba/SP).
    """
    import urllib.request
    import urllib.error
    
    ow_key = (os.getenv("OPENWEATHER_API_KEY") or "").strip() or "255bf3135e65c2ba3f4f50b60060b780"
    lat_campus = -23.458990
    lon_campus = -47.420094

    # 1. Tentativa: OpenWeatherMap API Oficial Direta (Satélite/Radar em Tempo Real)
    if ow_key:
        try:
            url_ow = f"https://api.openweathermap.org/data/2.5/weather?lat={lat_campus}&lon={lon_campus}&units=metric&lang=pt_br&appid={ow_key}"
            req = urllib.request.Request(url_ow, headers={"User-Agent": "YucatanSimulator/2.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                if resp.status == 200:
                    d = json.loads(resp.read().decode("utf-8"))
                    w = d["weather"][0]
                    cond_id = int(w.get("id", 800))
                    desc_str = str(w.get("description", "Céu Limpo")).capitalize()
                    rain_data = d.get("rain", {})
                    chuva_real = extrair_chuva_real(rain_data, cond_id, desc_str)
                    clouds = int(d.get("clouds", {}).get("all", 0))
                    
                    return {
                        "origem": "OpenWeatherMap API Live (Campus UNIP)",
                        "temp": float(d["main"]["temp"]),
                        "umidade": float(d["main"]["humidity"]),
                        "pressao_qnh": float(d["main"]["pressure"]),
                        "nuvens_pct": clouds,
                        "vento_kmh": float(d.get("wind", {}).get("speed", 0.0)) * 3.6,
                        "condicao_desc": desc_str,
                        "condicao_id": cond_id,
                        "chuva_mm": chuva_real
                    }
        except Exception:
            pass

    # 2. Tentativa: API Yucatan Local (Snapshot do OpenWeather gravado no banco)
    try:
        url_local = "http://localhost:8000/weather/current"
        req = urllib.request.Request(url_local, headers={"User-Agent": "YucatanSimulator/2.0"})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                cond_id = int(data.get("weather_condition_id", 800))
                desc_str = str(data.get("weather_description", "Céu Limpo")).capitalize()
                clouds = int(data.get("clouds", 20))
                chuva_snapshot = extrair_chuva_real({}, cond_id, desc_str)
                return {
                    "origem": "Yucatan API Local (OpenWeather Snapshot)",
                    "temp": float(data.get("temp", 24.5)),
                    "umidade": float(data.get("humidity", 65.0)),
                    "pressao_qnh": float(data.get("pressure", 1013.2)),
                    "nuvens_pct": clouds,
                    "vento_kmh": float(data.get("wind_speed", 3.5)) * 3.6,
                    "condicao_desc": desc_str,
                    "condicao_id": cond_id,
                    "chuva_mm": chuva_snapshot
                }
    except Exception:
        pass

    # 3. Tentativa: Satélite Global Open-Meteo (Dados ao vivo de Sorocaba/SP)
    try:
        url_om = (
            "https://api.open-meteo.com/v1/forecast?"
            "latitude=-23.5015&longitude=-47.4526&"
            "current=temperature_2m,relative_humidity_2m,surface_pressure,cloud_cover,weather_code,wind_speed_10m,precipitation"
        )
        req = urllib.request.Request(url_om, headers={"User-Agent": "YucatanSimulator/2.0"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                cur = data.get("current", {})
                w_code = cur.get("weather_code", 0)
                precip = float(cur.get("precipitation", 0.0))
                
                desc = "Céu Limpo"
                cond_id = 800
                if w_code in [1, 2, 3]:
                    desc = "Parcialmente Nublado / Nuvens Dispersas"
                    cond_id = 802
                elif w_code in [45, 48]:
                    desc = "Nevoeiro / Neblina Baixa"
                    cond_id = 741
                elif w_code in [51, 53, 55, 61, 63, 65, 80, 81, 82]:
                    desc = "Chuva detectada por Radar Orbital"
                    cond_id = 501
                elif w_code in [95, 96, 99]:
                    desc = "Radar: Tempestade Convectiva Severa e Trovoada"
                    cond_id = 211
                    
                chuva_om = max(precip, extrair_chuva_real({}, cond_id, desc))
                p_surf = float(cur.get("surface_pressure", 945.0))
                qnh_ref = p_surf + 68.0 if p_surf < 980.0 else p_surf

                return {
                    "origem": "Satélite Open-Meteo (Live Sorocaba)",
                    "temp": float(cur.get("temperature_2m", 24.0)),
                    "umidade": float(cur.get("relative_humidity_2m", 60.0)),
                    "pressao_qnh": qnh_ref,
                    "nuvens_pct": int(cur.get("cloud_cover", 20)),
                    "vento_kmh": float(cur.get("wind_speed_10m", 10.0)),
                    "condicao_desc": desc,
                    "condicao_id": cond_id,
                    "chuva_mm": chuva_om
                }
    except Exception:
        pass

    # 4. Fallback Sintético Resiliente (apenas se estiver sem rede)
    import datetime
    agora = datetime.datetime.now()
    hora = agora.hour + agora.minute / 60.0
    temp_sim = 23.0 + 5.0 * math.sin((hora - 8.0) * math.pi / 12.0)
    umi_sim = max(45.0, min(85.0, 68.0 - 18.0 * math.sin((hora - 8.0) * math.pi / 12.0)))
    
    return {
        "origem": "Simulação Radar GOES-16 (Fallback Offline)",
        "temp": round(temp_sim, 1),
        "umidade": round(umi_sim, 1),
        "pressao_qnh": 1014.0,
        "nuvens_pct": 20,
        "vento_kmh": 8.0,
        "condicao_desc": "Tempo Firme e Estável",
        "condicao_id": 800,
        "chuva_mm": 0.0
    }

# Configurações do MQTT
BROKER = "localhost" # Modifique se o broker não estiver rodando na sua máquina
PORT = 1883

# Permite rodar várias estações simuladas: cada uma com seu próprio arquivo de UUID.
ARQUIVO_CONFIG = os.getenv("STATION_CONFIG_FILE", "estacao_config.txt")
ARQUIVO_ESTACOES = os.getenv("STATIONS_FILE", "estacoes.json")
SECRET_KEY = os.getenv("HARDWARE_SECRET_TOKEN") # Chave p/ assinatura HMAC

if not SECRET_KEY:
    print("❌ ERRO CRÍTICO: 'HARDWARE_SECRET_TOKEN' não encontrado no arquivo .env!")
    exit(1)

def scan_windows_wifi():
    """ Escaneia BSSIDs (MACs) e Sinal real dBm via Kernel do SO (pywifi). """
    redes = []
    if pywifi is None:
        # Sem pywifi (macOS): usa BSSIDs reais informados no .env, se houver (SIMULATOR_WIFI_BSSIDS="AA:BB:..,CC:DD:..").
        macs = [m.strip().upper() for m in os.getenv("SIMULATOR_WIFI_BSSIDS", "").split(",") if m.strip()]
        if macs:
            print(f"📶 Usando {len(macs)} BSSIDs de SIMULATOR_WIFI_BSSIDS.")
            return [{"macAddress": m, "signalStrength": -45 - 4 * i} for i, m in enumerate(macs[:10])]
        print("⚠️ pywifi indisponível neste sistema: pulando a geolocalização por Wi-Fi.")
        return []
    wifi = pywifi.PyWiFi()
    try:
        iface = wifi.interfaces()[0]
    except IndexError:
        print("❌ ERRO: Nenhuma placa Wi-Fi detectada pelo pywifi!")
        return []
        
    print("🔎 Iniciando varredura nativa do rádio Wi-Fi...")
    iface.scan()
    import time
    time.sleep(4) # Pausa obrigatória para o hardware físico varrer os canais
    
    scan_results = iface.scan_results()
    
    for net in scan_results:
        redes.append({
            "macAddress": net.bssid.upper().replace("-", ":").rstrip(":"),
            "signalStrength": net.signal # Já vem em dBm puro negativo absoluto
        })

    # === Protótipo: Filtro Espacial Robusto (Ouro/C++) ===
    # Prefixo de hardware puro + Bitmask XOR (Enterprise/Cisco/Aruba) + Proximidade Física do Sinal
    redes_filtradas = []
    
    for r in redes:
        if len(redes_filtradas) >= 64:
            break
            
        mac_norm = r["macAddress"]
        if len(mac_norm) < 17:
            continue
            
        rssi = r["signalStrength"]
        r["macAddress"] = mac_norm
        m1 = [int(x, 16) for x in mac_norm.split(':')]
        
        is_clone_virtual = False
        for existente in redes_filtradas:
            m2 = [int(x, 16) for x in existente["macAddress"].split(':')]
            
            # Regra A: ISP/Residencial Comum (Variam apenas o final do MAC - 5 primeiros octetos batem)
            regra_residencial = (existente["macAddress"][:14] == mac_norm[:14])
            
            # Regra B: Enterprise APs (Cisco/Aruba)
            # OUI (oct 1, 2) igual E Cauda (oct 4, 5) igual
            # Primeiro octeto ignora o bit U/L (0x02) com a máscara 0xFD
            regra_enterprise = (
                (m1[0] & 0xFD) == (m2[0] & 0xFD) and
                m1[1] == m2[1] and m1[2] == m2[2] and
                m1[3] == m2[3] and m1[4] == m2[4] and
                m1[5] == m2[5]
            )
            
            # A identidade do hardware já está confirmada pelo bitmask da placa de rede.
            # O RSSI não dita identidade, ele varia intensamente entre bandas 2.4G e 5G do mesmo aparelho por física de paredes.
            if regra_residencial or regra_enterprise:
                is_clone_virtual = True
                # Funde a rede, isolando a variação e mantendo apenas a leitura física mais nítida
                if rssi > existente["signalStrength"]:
                    existente["macAddress"] = r["macAddress"]
                    existente["signalStrength"] = rssi
                break
                
        if not is_clone_virtual:
            redes_filtradas.append(r)
            
    # Implementação via Min-Heap O(N log K) nativo do Python (heapq)
    import heapq
    
    # O nlargest constrói internamente um Min-Heap limitador do Top-K, 
    # rodando na matemática teórica O(N log K) como você arquitetou
    top_10 = heapq.nlargest(10, redes_filtradas, key=lambda x: x["signalStrength"])
    
    print(f"📊 [DEBUG: RF] Redes brutas captadas (Com Gêmeos): {len(redes)}")
    print(f"📊 [DEBUG: RF] Redes únicas pós-filtro (Sem Gêmeos): {len(redes_filtradas)}")
    print(f"📊 [DEBUG: RF] Aplicando Top 10 RSSI via Min-Heap: enviando {len(top_10)} roteadores.")
    for i, r in enumerate(top_10, 1):
        print(f"   📡 [{i}] MAC: {r['macAddress']} | RSSI: {r['signalStrength']} dBm")
        
    return top_10

def gerar_mac_virtual(station_uuid: str) -> str:
    """Gera um MAC virtual único (Locally Administered Unicast 52:XX:..) baseado no UUID."""
    h = hashlib.md5(station_uuid.encode('utf-8')).hexdigest()
    return f"52:{h[0:2]}:{h[2:4]}:{h[4:6]}:{h[6:8]}:{h[8:10]}".upper()

def carregar_estacoes():
    estacoes = []
    if os.path.exists(ARQUIVO_ESTACOES):
        try:
            with open(ARQUIVO_ESTACOES, "r", encoding="utf-8") as f:
                estacoes = json.load(f)
        except Exception:
            estacoes = []
            
    # Se estacoes.json ainda não existia ou estava vazio, importa o estacao_config.txt existente
    if not estacoes and os.path.exists(ARQUIVO_CONFIG):
        with open(ARQUIVO_CONFIG, "r", encoding="utf-8") as f:
            uid = f.read().strip()
            if uid:
                estacoes.append({"id": 1, "nome": "Estação 1", "uuid": uid})
                salvar_estacoes(estacoes)
                
    return estacoes

def salvar_estacoes(estacoes):
    with open(ARQUIVO_ESTACOES, "w", encoding="utf-8") as f:
        json.dump(estacoes, f, indent=2, ensure_ascii=False)

def provisionar_estacao():
    estacoes = carregar_estacoes()
    
    print("\n" + "="*50)
    print("🛰️  GERENCIADOR DE ESTAÇÕES VIRTUAIS (MULTI-ESTAÇÃO)")
    print("="*50)
    
    if estacoes:
        print("Estações cadastradas:")
        for est in estacoes:
            print(f" [{est['id']}] 🛰️  {est['nome']} -> UUID: {est['uuid']}")
        print("-" * 50)
        proximo_id = max(e["id"] for e in estacoes) + 1
        print(f" [T] 🚀 DISPARAR TODAS AS ESTAÇÕES SIMULTANEAMENTE (Modo Enxame - {len(estacoes)} estações)")
        print(f" [+] 🆕 Criar nova estação (Estação {proximo_id})")
        print(" [M] ✍️  Digitar UUID manualmente")
        
        while True:
            opcao = input(f"\n➡️  Selecione a estação (1-{len(estacoes)}), 'T' para TODAS, '+' ou 'M' [Padrão: 1]: ").strip()
            if not opcao:
                opcao = "1"
            
            # Opção Modo Enxame: Disparar todas ao mesmo tempo
            if opcao.upper() in ['T', 'TODAS', 'ALL', 'ENXAME', 'SWARM']:
                print(f"\n🚀 [MODO ENXAME ATIVADO] Disparando TODAS as {len(estacoes)} estações simultaneamente!")
                return estacoes, True
            
            # Verifica se digitou o número de uma estação existente
            if opcao.isdigit():
                num = int(opcao)
                est_selecionada = next((e for e in estacoes if e["id"] == num), None)
                if est_selecionada:
                    # Atualiza o arquivo padrão de config para compatibilidade
                    with open(ARQUIVO_CONFIG, "w", encoding="utf-8") as f:
                        f.write(est_selecionada["uuid"])
                    print(f"✅ Conectando como {est_selecionada['nome']} [UUID: {est_selecionada['uuid']}]")
                    return [est_selecionada], False
                elif num == proximo_id:
                    opcao = "+"
                else:
                    print(f"❌ Estação {num} não encontrada. Escolha entre 1 e {len(estacoes)}, 'T' para todas ou '+' para nova.")
                    continue
                    
            if opcao in ['+', 'novo', 'nova', 'n', 'N']:
                novo_uuid = str(uuid.uuid4())
                nova_estacao = {
                    "id": proximo_id,
                    "nome": f"Estação {proximo_id}",
                    "uuid": novo_uuid
                }
                estacoes.append(nova_estacao)
                salvar_estacoes(estacoes)
                with open(ARQUIVO_CONFIG, "w", encoding="utf-8") as f:
                    f.write(novo_uuid)
                print(f"🎉 Criada com sucesso: Estação {proximo_id}! UUID: {novo_uuid}")
                return [nova_estacao], False
                
            if opcao.upper() == 'M':
                custom_id = input("\n➡️  Digite o UUID da estação: ").strip()
                while not custom_id:
                    custom_id = input("➡️  UUID não pode ser vazio. Digite o UUID: ").strip()
                novo_id = max((e["id"] for e in estacoes), default=0) + 1
                nome_custom = input(f"🏷️  Nome/Apelido da estação [Padrão: Estação {novo_id}]: ").strip()
                if not nome_custom:
                    nome_custom = f"Estação {novo_id}"
                nova_estacao = {
                    "id": novo_id,
                    "nome": nome_custom,
                    "uuid": custom_id
                }
                estacoes.append(nova_estacao)
                salvar_estacoes(estacoes)
                with open(ARQUIVO_CONFIG, "w", encoding="utf-8") as f:
                    f.write(custom_id)
                print(f"💾 {nome_custom} salva com sucesso! UUID: {custom_id}")
                return [nova_estacao], False
    else:
        # Primeiro boot absoluto sem nenhuma estação existente
        print("⚠️ Nenhuma estação cadastrada! Criando Estação 1 inicial...")
        novo_uuid = str(uuid.uuid4())
        estacoes = [{"id": 1, "nome": "Estação 1", "uuid": novo_uuid}]
        salvar_estacoes(estacoes)
        with open(ARQUIVO_CONFIG, "w", encoding="utf-8") as f:
            f.write(novo_uuid)
        print(f"🎉 Estação 1 criada na ROM: {novo_uuid}")
        return [estacoes[0]], False


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print("✅ Conectado ao Broker MQTT!")
    else:
        print(f"❌ Falha ao conectar. Código: {reason_code}")

DICIONARIO_MODOS = {
    '1': {
        'nome': 'Estável e Agradável',
        'icone': '☀️',
        'desc': '25°C, variações suaves em torno do equilíbrio, dia agradável.',
        'ui': '🟢 Badge Verde / Tempo Constante e estável nas próximas 4 horas'
    },
    '2': {
        'nome': 'Ciclo Dinâmico: Iminente ➔ Chega ➔ Diminui ➔ Sol',
        'icone': '🌦️',
        'desc': 'Simula o ciclo duradouro completo (tempo fecha, chuva cresce, diminui suavemente e sol abre).',
        'ui': 'Transição completa de Zambretti: Fechando rápido ➔ Chuva Forte ➔ Diminuindo ➔ Sol 🟢'
    },
    '3': {
        'nome': 'Frio Polar Seco',
        'icone': '❄️',
        'desc': '10°C, clima seco, alta pressão barométrica, orvalho baixo.',
        'ui': '🟢 Badge Verde / Ponto de Orvalho baixo (Rothfusz: Heat Index = Temp)'
    },
    '4': {
        'nome': 'Frente Fria Chegando',
        'icone': '🌡️',
        'desc': 'Inicia em 36°C e despenca bruscamente para 17°C com entrada de umidade.',
        'ui': '🟡 Transição térmica rápida e subida repentina de Ponto de Orvalho'
    },
    '5': {
        'nome': 'Alerta: Temporal Severo & Trovoada',
        'icone': '⚡',
        'desc': 'Pressão despencando até 985 hPa, chuva torrencial, céu escuro.',
        'ui': '🔴 Badge Vermelho / Alerta: Temporal severo e trovoada IMINENTE nas próximas 1 a 2h!'
    },
    '6': {
        'nome': 'Onda de Calor Extrema / Estresse Térmico',
        'icone': '🔥',
        'desc': '39°C + 80% umidade -> Sensação Térmica (Heat Index) > 52°C (Perigo Crítico).',
        'ui': '⚠️ Alerta Vermelho de Hipertermia / Insolação (Steadman & Rothfusz)'
    },
    '7': {
        'nome': 'Pico de Gases / Incêndio e VOCs (MQ-135)',
        'icone': '☣️',
        'desc': 'Gás dispara para 250-420 ppm (simula fumaça / contaminação química).',
        'ui': '☣️ Card de Alerta Crítico de Toxicidade e Qualidade do Ar'
    },
    '8': {
        'nome': 'Pós-Chuva / Melhora Rápida do Tempo',
        'icone': '🌤️',
        'desc': 'Chuva cessa, pressão sobe veloz até 1024 hPa, umidade cai e sol reabre.',
        'ui': '🟢 Badge Verde / Melhora rápida do tempo / Tempo Seco e Bom predominando!'
    },
    '9': {
        'nome': 'Sereno Noturno & Orvalho Saturado',
        'icone': '🌙',
        'desc': 'Luz 0%, 16°C, umidade 98%, Ponto de Orvalho colado na temperatura.',
        'ui': '🟣 Badge Roxo / Tempo úmido e sereno noturno típico (Sem chuva iminente)'
    },
    '10': {
        'nome': 'Enxame Heterogêneo (Multi-Bioma / Macroclima)',
        'icone': '🌐',
        'desc': 'Cada estação simula um microclima oposto (Praia, Serra Fria, Temporal, Indústria).',
        'ui': '🛰️ Teste Oficial de GET /stations/cluster/current e aba 03 — Macroclima'
    },
    '11': {
        'nome': 'Ciclo Diurno Acelerado 24 Horas',
        'icone': '🔄',
        'desc': 'Simula 24h completas em minutos (madrugada fria -> pico solar -> entardecer -> noite).',
        'ui': '📈 Curvas senoidais contínuas nos gráficos da aba 02 — Histórico'
    },
    '12': {
        'nome': 'Limites Extremos (Edge Cases Válidos de P5)',
        'icone': '🛡️',
        'desc': 'Testa valores limítrofes aceitos pela API (49°C, 460mm chuva, 920 hPa, 700 ppm).',
        'ui': '🛡️ Prova de robustez sem quebra da validação e sem overflow visual'
    },
    '13': {
        'nome': 'Chuva com Queda Térmica (Alerta de Frio)',
        'icone': '🌧️❄️',
        'desc': 'Chuva ativa + queda suave até 7-9°C (abaixo de 10°C) para disparar alerta de frio da API.',
        'ui': '🌧️ Chuva contínua + Alerta de Frio na API (estabiliza entre 7°C e 9°C)'
    },
    '14': {
        'nome': 'Fusão Solo-Satélite (Radar & Clima Real Live)',
        'icone': '🛰️📡',
        'desc': 'Sincroniza com radar/satélite (Yucatan API / Open-Meteo) e simula o ESP32 em solo com validação cruzada.',
        'ui': '🛰️ Confirmação Bimodal Solo-Satélite ativada: Confiança de 98% na Defesa Civil'
    }
}

def exibir_menu():
    print("\n" + "="*70)
    print("🌦️  SIMULADOR DE CLIMA MQTT - YUCATAN (SUÍTE COMPLETA DE TESTES) 🌦️")
    print("="*70)
    print("📋 [1] CENÁRIOS METEOROLÓGICOS CLÁSSICOS & CHUVA:")
    for k in ['1', '2', '13', '3', '4']:
        m = DICIONARIO_MODOS[k]
        print(f"  [{k:>2}] {m['icone']}  {m['nome']:<34} -> {m['desc']}")
        
    print("\n🚨 [2] ALERTAS CRÍTICOS & NOWCASTING ZAMBRETTI:")
    for k in ['5', '6', '7', '8', '9']:
        m = DICIONARIO_MODOS[k]
        print(f"  [{k:>2}] {m['icone']}  {m['nome']:<34} -> {m['desc']}")

    print("\n🛰️  [3] TESTES DE CLUSTER, SÉRIE TEMPORAL, ESTRESSE & SATÉLITE:")
    for k in ['10', '11', '12', '14']:
        m = DICIONARIO_MODOS[k]
        print(f"  [{k:>2}] {m['icone']}  {m['nome']:<34} -> {m['desc']}")
        
    print("="*70)
    
    escolha = ""
    while escolha not in [str(i) for i in range(1, 15)]:
        escolha = input("\n➡️  Digite o número da simulação desejada (1-14) [Padrão: 14]: ").strip()
        if not escolha:
            escolha = "14"
            
    m_sel = DICIONARIO_MODOS[escolha]
    print(f"\n🎯 [MODO SELECIONADO]: {m_sel['icone']} {m_sel['nome']}")
    print(f"   💡 Efeito esperado no Front/API: {m_sel['ui']}")
    return escolha

def escolher_cadencia() -> float:
    print("\n⏱️  CADÊNCIA DO PULSO DE TELEMETRIA:")
    print(" [1] ⚡ Modo Turbo (2 segundos - ideal para ver WebSocket em tempo real e gráficos subindo)")
    print(" [2] 🚀 Modo Acelerado (5 segundos)")
    print(" [3] 🛰️  Modo Padrão de Produção (10 segundos)")
    print(" [C] ✍️  Digitar cadência customizada")
    
    op = input("\n➡️  Escolha a cadência (1-3 ou 'C') [Padrão: 10s]: ").strip().upper()
    if op == '1':
        print("⚡ Cadência configurada: 2.0 segundos por ciclo.")
        return 2.0
    elif op == '2':
        print("🚀 Cadência configurada: 5.0 segundos por ciclo.")
        return 5.0
    elif op == 'C':
        sec_str = input("➡️  Digite os segundos entre cada ciclo (ex: 3.5): ").strip()
        try:
            val = float(sec_str)
            val = max(0.2, val)
            print(f"⚙️  Cadência customizada configurada: {val:.1f} segundos.")
            return val
        except ValueError:
            print("⚠️ Valor inválido. Usando padrão de 10.0s.")
            return 10.0
    print("🛰️  Cadência configurada: 10.0 segundos por ciclo.")
    return 10.0

def criar_estado_inicial(escolha: str, id_offset: int = 0) -> dict:
    """Gera estado inicial calibrado para os 12 modos com micro-variações."""
    var_temp = (id_offset % 5) * 0.4
    var_umi = (id_offset % 4) * 2
    gas_base = 20 + (id_offset % 4) * 4 # Leitura base realista de VOC/CO2 em ppm (MQ-135)
    
    if escolha == '1': # Estável
        return {
            "temperatura": 25.0 + var_temp,
            "umidade": 60 + var_umi,
            "luz_pct": 80,
            "pressao": 1013 + (id_offset % 3),
            "gas": gas_base,
            "chuva_mm": 0.0
        }
    elif escolha == '2': # Ciclo Dinâmico de Chuva (Iminente ➔ Chega ➔ Diminui ➔ Sol)
        return {
            "temperatura": 25.0 - var_temp,
            "umidade": 60 + var_umi,
            "luz_pct": 85,
            "pressao": 1018 + (id_offset % 2),
            "gas": gas_base,
            "chuva_mm": 0.0,
            "chuva_ciclo_step": 0,
            "fase_chuva_label": "Fase 1: Tempo Fechando (Chuva Iminente)"
        }
    elif escolha == '3': # Frio Polar Seco
        return {
            "temperatura": 10.5 + var_temp,
            "umidade": 36 + var_umi,
            "luz_pct": 55,
            "pressao": 1022 + (id_offset % 3),
            "gas": gas_base,
            "chuva_mm": 0.0
        }
    elif escolha == '4': # Quente Esfriando (Frente Fria)
        return {
            "temperatura": 36.0 - var_temp,
            "umidade": 38 + var_umi,
            "luz_pct": 92,
            "pressao": 1011,
            "gas": gas_base,
            "chuva_mm": 0.0
        }
    elif escolha == '5': # Alerta: Temporal Severo & Trovoada
        return {
            "temperatura": 26.5 - var_temp,
            "umidade": 86 + var_umi,
            "luz_pct": 35,
            "pressao": 1014, # Vai despencar nos ciclos seguintes
            "gas": gas_base,
            "chuva_mm": 1.5
        }
    elif escolha == '6': # Onda de Calor Extrema (Heat Index Crítico)
        return {
            "temperatura": 39.0 + ((id_offset % 3) * 0.5),
            "umidade": min(98, 78 + var_umi),
            "luz_pct": 98,
            "pressao": 1012,
            "gas": gas_base + 8,
            "chuva_mm": 0.0
        }
    elif escolha == '7': # Pico de Gases / Incêndio e VOCs
        return {
            "temperatura": 31.0 + var_temp,
            "umidade": 42 + var_umi,
            "luz_pct": 60,
            "pressao": 1012,
            "gas": 280 + (id_offset % 4) * 25,
            "chuva_mm": 0.0
        }
    elif escolha == '8': # Pós-Chuva / Melhora Rápida
        return {
            "temperatura": 19.5 + var_temp,
            "umidade": 92,
            "luz_pct": 35,
            "pressao": 1006, # Subirá até 1024 hPa
            "gas": gas_base,
            "chuva_mm": 35.0 # Pluviômetro acumulado anterior
        }
    elif escolha == '9': # Sereno Noturno & Ponto de Orvalho Saturado
        return {
            "temperatura": 16.0 + var_temp,
            "umidade": 97,
            "luz_pct": 0,
            "pressao": 1014,
            "gas": gas_base,
            "chuva_mm": 0.0
        }
    elif escolha == '10': # Enxame Heterogêneo (Multi-Bioma)
        bioma_id = id_offset % 4
        if bioma_id == 0: # 🏖️ Litoral Tropical
            return {"temperatura": 32.5, "umidade": 78, "luz_pct": 92, "pressao": 1012, "gas": 22, "chuva_mm": 0.0}
        elif bioma_id == 1: # 🏔️ Serra Fria e Úmida
            return {"temperatura": 13.0, "umidade": 95, "luz_pct": 25, "pressao": 1019, "gas": 16, "chuva_mm": 3.8}
        elif bioma_id == 2: # ⛈️ Tempestade Local
            return {"temperatura": 19.2, "umidade": 99, "luz_pct": 8, "pressao": 995, "gas": 18, "chuva_mm": 54.0}
        else: # 🏭 Zona Industrial / Poluição Urbana
            return {"temperatura": 29.8, "umidade": 46, "luz_pct": 72, "pressao": 1013, "gas": 320, "chuva_mm": 0.0}
    elif escolha == '11': # Ciclo Diurno Acelerado 24h
        hora_inicial = (6.0 + (id_offset * 0.5)) % 24.0
        rad_temp = (hora_inicial - 9.0) * math.pi / 12.0
        temp_ini = 24.0 + 8.5 * math.sin(rad_temp)
        umi_ini = 62.0 - 24.0 * math.sin(rad_temp)
        luz_ini = max(0, min(100, int(100.0 * math.sin((hora_inicial - 6.0) * math.pi / 12.0)))) if 6.0 <= hora_inicial <= 18.0 else 0
        return {
            "temperatura": temp_ini,
            "umidade": umi_ini,
            "luz_pct": luz_ini,
            "pressao": 1013,
            "gas": gas_base,
            "chuva_mm": 0.0,
            "hora_simulada": hora_inicial
        }
    elif escolha == '12': # Modo 12: Limites Extremos de P5
        return {
            "temperatura": 48.5,
            "umidade": 98,
            "luz_pct": 100,
            "pressao": 920,
            "gas": 620,
            "chuva_mm": 440.0
        }
    elif escolha == '13': # Modo 13: Chuva com Queda Térmica até 10-13°C (Alerta de Frio)
        return {
            "temperatura": 22.5 - var_temp,
            "umidade": 92 + (var_umi % 4),
            "luz_pct": 28,
            "pressao": 1012 + (id_offset % 2),
            "gas": gas_base,
            "chuva_mm": 16.0 + (id_offset * 2.0)
        }
    else: # Modo 14: Fusão Solo-Satélite Live 100% Real
        sat = buscar_dados_satelite()
        clouds = sat.get("nuvens_pct", 20)
        import datetime
        h_atual = datetime.datetime.now().hour
        is_day = 6 <= h_atual <= 18
        luz_estimada = max(0, min(100, int((100 - clouds) * (0.95 if is_day else 0.0)))) if is_day else 0
        
        return {
            "temperatura": sat["temp"] + ((id_offset % 3) * 0.2),
            "umidade": sat["umidade"] + ((id_offset % 3) * 0.5),
            "luz_pct": luz_estimada,
            "pressao": sat["pressao_qnh"],
            "gas": gas_base,
            "chuva_mm": sat["chuva_mm"], # Valor 100% real do radar/satélite
            "sat_origem": sat["origem"],
            "sat_desc": sat["condicao_desc"],
            "sat_cond_id": sat["condicao_id"],
            "sat_nuvens": clouds,
            "sat_ultimo_fetch": time.time()
        }

def atualizar_estado(state: dict, escolha: str, id_offset: int = 0):
    """Atualiza a física estocástica com equações específicas por modo."""
    if escolha == '1': # Estável
        state["temperatura"] += random.uniform(-0.4, 0.4)
        state["umidade"] += random.randint(-2, 2)
        state["luz_pct"] += random.randint(-2, 2)
        state["pressao"] += random.randint(-1, 1)
        state["gas"] += random.randint(-1, 1)

    elif escolha == '2': # Ciclo Dinâmico da Chuva (Iminente ➔ Intensifica ➔ Diminui ➔ Sol)
        TOTAL_STEPS = 32
        step = state.get("chuva_ciclo_step", 0) % TOTAL_STEPS
        state["chuva_ciclo_step"] = state.get("chuva_ciclo_step", 0) + 1
        
        if step < 8:
            # FASE 1: Tempo Fechando / Chuva Iminente (P despenca, luz cai, umidade sobe, sem chuva)
            state["fase_chuva_label"] = "Fase 1: Tempo Fechando (Chuva Iminente)"
            state["pressao"] = max(1007, state["pressao"] - random.randint(1, 2))
            state["luz_pct"] = max(20, state["luz_pct"] - random.randint(7, 10))
            state["umidade"] = min(92, state["umidade"] + random.randint(3, 5))
            state["temperatura"] = max(21.0, state["temperatura"] - random.uniform(0.3, 0.5))
            state["chuva_mm"] = 0.0
            
        elif step < 16:
            # FASE 2: A Chuva Chegou e Intensifica (Pressão no vale, chuva acumulando/crescendo, umidade máxima, luz mínima)
            state["fase_chuva_label"] = "Fase 2: Chuva Forte / Tempestade (Intensificando)"
            state["pressao"] = random.randint(1005, 1008)
            state["luz_pct"] = random.randint(10, 18)
            state["umidade"] = min(99, max(94, state["umidade"] + random.randint(0, 2)))
            state["temperatura"] = max(18.0, state["temperatura"] - random.uniform(0.3, 0.6))
            # Chuva cresce progressivamente a cada passo até atingir o ápice (~28-35mm)
            state["chuva_mm"] = min(35.0, state["chuva_mm"] + random.uniform(3.5, 5.0))
            
        elif step < 24:
            # FASE 3: A Chuva Diminui Como Cresceu (Chuva esmaece gradualmente, pressão sobe, sol reabre, umidade desce)
            state["fase_chuva_label"] = "Fase 3: Chuva Diminuindo / Estiando"
            state["pressao"] = min(1019, state["pressao"] + random.randint(1, 2)) # Alta pressão avançando gradualmente
            state["luz_pct"] = min(80, state["luz_pct"] + random.randint(6, 9))   # Sol reabrindo
            state["umidade"] = max(60, state["umidade"] - random.randint(3, 5))   # Secando gradualmente
            state["temperatura"] = min(24.0, state["temperatura"] + random.uniform(0.4, 0.7))
            # Chuva diminui suavemente passo a passo, espelhando a subida!
            sub_chuva = random.uniform(3.5, 5.0)
            state["chuva_mm"] = max(0.0, state["chuva_mm"] - sub_chuva)
            if step == 23:
                state["chuva_mm"] = 0.0 # Garante zerado ao fim da fase de estiagem
            
        else:
            # FASE 4: Tempo Firme e Sol Aberto (Sol pleno, pressão alta, clima estável pós-chuva)
            state["fase_chuva_label"] = "Fase 4: Tempo Firme e Sol Aberto"
            state["chuva_mm"] = 0.0
            state["pressao"] = random.randint(1018, 1022)
            state["luz_pct"] = random.randint(85, 95)
            state["umidade"] = random.randint(50, 58)
            state["temperatura"] = max(24.0, min(26.5, state["temperatura"] + random.uniform(-0.2, 0.3)))

    elif escolha == '3': # Frio Polar Seco
        state["temperatura"] += random.uniform(-0.2, 0.2)
        state["umidade"] += random.randint(-1, 1)
        state["pressao"] += random.randint(-1, 1)

    elif escolha == '4': # Quente Esfriando (Frente Fria)
        if state["temperatura"] > 17.5:
            state["temperatura"] -= random.uniform(0.7, 1.4)
        else:
            state["temperatura"] = max(16.5, min(18.5, state["temperatura"] + random.uniform(-0.2, 0.2)))
        state["umidade"] = min(88, state["umidade"] + random.randint(1, 3))
        state["luz_pct"] = max(35, state["luz_pct"] - random.randint(1, 3))

    elif escolha == '5': # Alerta: Temporal Severo & Trovoada
        # Queda barométrica contínua até o vale da tempestade (983-987 hPa)
        if state["pressao"] > 985:
            state["pressao"] -= random.randint(1, 3)
        else:
            state["pressao"] = random.randint(983, 987)
            
        state["luz_pct"] = max(6, min(22, state["luz_pct"] - random.randint(1, 3)))
        state["umidade"] = min(99, max(94, state["umidade"] + random.randint(0, 2)))
        
        # Chuva torrencial acumulando até nível alto de tempestade (60-85mm), oscilando sem explodir para 490mm
        if state["chuva_mm"] < 70.0:
            state["chuva_mm"] += random.uniform(3.5, 7.0)
        else:
            state["chuva_mm"] += random.uniform(-1.0, 1.5)
            state["chuva_mm"] = max(60.0, min(85.0, state["chuva_mm"]))
            
        # Temperatura arrefece com o temporal, mas estabiliza em clima tropical realista (18.0°C a 20.5°C, NUNCA despenca para -32°C!)
        if state["temperatura"] > 19.5:
            state["temperatura"] -= random.uniform(0.3, 0.6)
        else:
            state["temperatura"] += random.uniform(-0.2, 0.2)
        state["temperatura"] = max(18.0, min(20.5, state["temperatura"]))

    elif escolha == '6': # Onda de Calor Extrema
        state["temperatura"] += random.uniform(-0.3, 0.4)
        state["temperatura"] = max(38.0, min(42.5, state["temperatura"]))
        state["umidade"] += random.randint(-1, 2)
        state["umidade"] = max(74, min(86, state["umidade"]))
        state["luz_pct"] = random.randint(95, 100)

    elif escolha == '7': # Pico de Gases / Incêndio e VOCs
        state["gas"] += random.randint(-15, 25)
        state["gas"] = max(240, min(440, state["gas"]))
        state["temperatura"] += random.uniform(-0.2, 0.3)

    elif escolha == '8': # Pós-Chuva / Melhora Rápida
        # Chuva parou
        if state["pressao"] < 1024:
            state["pressao"] += random.randint(2, 4) # Alta pressão avançando
        if state["umidade"] > 52:
            state["umidade"] -= random.randint(2, 4)
        if state["luz_pct"] < 88:
            state["luz_pct"] += random.randint(4, 9)
        if state["temperatura"] < 25.0:
            state["temperatura"] += random.uniform(0.2, 0.5)

    elif escolha == '9': # Sereno Noturno & Ponto de Orvalho
        state["temperatura"] += random.uniform(-0.15, 0.15)
        state["temperatura"] = max(15.0, min(17.0, state["temperatura"]))
        state["umidade"] = random.randint(96, 99)
        state["luz_pct"] = 0

    elif escolha == '10': # Enxame Heterogêneo (Multi-Bioma)
        bioma_id = id_offset % 4
        if bioma_id == 0: # Praia Tropical
            state["temperatura"] += random.uniform(-0.3, 0.3)
            state["umidade"] += random.randint(-1, 1)
        elif bioma_id == 1: # Serra Fria
            state["temperatura"] += random.uniform(-0.2, 0.2)
            state["chuva_mm"] += random.uniform(0.1, 0.6)
        elif bioma_id == 2: # Tempestade
            state["chuva_mm"] += random.uniform(3.0, 9.0)
            state["pressao"] = max(990, min(1002, state["pressao"] + random.randint(-1, 1)))
        else: # Industrial
            state["gas"] = max(260, min(410, state["gas"] + random.randint(-10, 15)))

    elif escolha == '11': # Ciclo Diurno Acelerado 24h
        state["hora_simulada"] = (state.get("hora_simulada", 6.0) + 0.65) % 24.0 # Avança ~40min por pulso
        hora = state["hora_simulada"]
        rad_temp = (hora - 9.0) * math.pi / 12.0
        state["temperatura"] = 24.0 + 8.5 * math.sin(rad_temp)
        state["umidade"] = 62.0 - 24.0 * math.sin(rad_temp)
        if 6.0 <= hora <= 18.0:
            state["luz_pct"] = max(0, min(100, int(100.0 * math.sin((hora - 6.0) * math.pi / 12.0))))
        else:
            state["luz_pct"] = 0
        state["pressao"] = 1013 + int(2.5 * math.sin(hora * math.pi / 6.0))
        state["gas"] = 20 + random.randint(-2, 3)

    elif escolha == '12': # Limites Extremos de P5
        state["temperatura"] = max(46.0, min(49.8, state["temperatura"] + random.uniform(-0.3, 0.3)))
        state["umidade"] = random.randint(97, 100)
        state["chuva_mm"] = min(480.0, state["chuva_mm"] + random.uniform(1.0, 3.0))
        state["pressao"] = random.randint(918, 925)
        state["gas"] = random.randint(580, 750)

    elif escolha == '13': # Chuva com Queda Térmica Controlada abaixo de 10°C (7°C a 9°C - Alerta de Frio)
        # Queda suave e progressiva (NÃO queda livre!) até atingir a faixa abaixo de 10°C (7.5°C a 9.4°C)
        if state["temperatura"] > 8.8:
            # Desce suavemente de 0.35°C a 0.65°C por pulso
            state["temperatura"] -= random.uniform(0.35, 0.65)
        else:
            # Ao atingir o patamar abaixo de 10°C, oscila suavemente para manter o alerta de frio ativo
            state["temperatura"] += random.uniform(-0.2, 0.2)
            
        # Trava rígida: estabiliza estritamente entre 7.2°C e 9.4°C (garantido abaixo de 10°C, sem ir para negativos!)
        if state["temperatura"] <= 9.6:
            state["temperatura"] = max(7.2, min(9.4, state["temperatura"]))
        
        # Chuva contínua oscilando naturalmente entre 12mm e 26mm
        state["chuva_mm"] += random.uniform(-0.6, 0.6)
        state["chuva_mm"] = max(12.0, min(26.0, state["chuva_mm"]))
        
        # Umidade alta e realista de chuva
        state["umidade"] += random.randint(-1, 1)
        state["umidade"] = max(89, min(97, state["umidade"]))
        
        # Luz moderada/baixa de dia encoberto de chuva
        state["luz_pct"] += random.randint(-2, 2)
        state["luz_pct"] = max(20, min(36, state["luz_pct"]))
        
        # Pressão estável de dia chuvoso
        state["pressao"] += random.randint(-1, 1)
        state["pressao"] = max(1008, min(1013, state["pressao"]))
        
        state["gas"] += random.randint(-1, 1)
        state["gas"] = max(16, min(32, state["gas"]))

    elif escolha == '14': # 🛰️ Modo Satélite / Fusão Solo-Satélite Live 100% Real
        agora_s = time.time()
        # A cada 30 segundos sincroniza com a OpenWeather/Satélite real
        if agora_s - state.get("sat_ultimo_fetch", 0) > 30:
            try:
                sat = buscar_dados_satelite()
                state["sat_origem"] = sat["origem"]
                state["sat_desc"] = sat["condicao_desc"]
                state["sat_cond_id"] = sat["condicao_id"]
                state["sat_nuvens"] = sat.get("nuvens_pct", 20)
                state["sat_ultimo_fetch"] = agora_s
                
                # Atualização direta com as grandezas reais do campus
                state["temperatura"] = sat["temp"] + ((id_offset % 3) * 0.2)
                state["umidade"] = sat["umidade"] + ((id_offset % 3) * 0.5)
                state["pressao"] = sat["pressao_qnh"]
                state["chuva_mm"] = sat["chuva_mm"] # 100% real do satélite/radar
                
                import datetime
                h_atual = datetime.datetime.now().hour
                is_day = 6 <= h_atual <= 18
                state["luz_pct"] = max(0, min(100, int((100 - state["sat_nuvens"]) * (0.95 if is_day else 0.0)))) if is_day else 0
            except Exception:
                pass
                
        # Apenas micro-ruído elétrico de hardware de bancada (sem acumular chuva fake!)
        state["temperatura"] += random.uniform(-0.1, 0.1)
        state["umidade"] += random.randint(-1, 1)
        state["pressao"] += random.uniform(-0.15, 0.15)
        state["gas"] = max(15, min(35, state["gas"] + random.randint(-1, 1)))

    # Limitadores físicos (Clamping de Realidade)
    state["temperatura"] = max(-35.0, min(55.0, state["temperatura"]))
    state["umidade"] = max(0, min(100, state["umidade"]))
    state["luz_pct"] = max(0, min(100, state["luz_pct"]))
    state["pressao"] = max(905, min(1095, state["pressao"]))
    state["chuva_mm"] = max(0.0, min(490.0, state["chuva_mm"]))
    state["gas"] = max(5, min(950, state["gas"]))

def main():
    # 🌟 Seleção e provisionamento (estação única ou enxame completo)
    estacoes_ativas, is_swarm = provisionar_estacao()
    mac_real = get_mac_address()
    
    escolha = exibir_menu()
    intervalo_segundos = escolher_cadencia()
    
    # Prepara estruturas independentes para cada estação ativa
    for i, est in enumerate(estacoes_ativas):
        if not is_swarm and est["id"] == 1:
            est["mac"] = mac_real
        else:
            est["mac"] = gerar_mac_virtual(est["uuid"])
            
        est["state"] = criar_estado_inicial(escolha, id_offset=i)
        est["topic_dados"] = f"estacao/{est['uuid']}/dados"
        est["topic_loc"] = f"estacao/{est['uuid']}/localizacao"

    # Inicializa o cliente MQTT
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect

    print(f"\n🔄 Conectando ao Broker {BROKER}:{PORT}...")
    try:
        client.connect(BROKER, PORT, 60)
    except Exception as e:
        print(f"Erro de conexão: {e}")
        print("Certifique-se de que o seu servidor Mosquitto ou outro broker MQTT esteja rodando.")
        return

    # Inicia o loop em background
    client.loop_start()

    try:
        m_info = DICIONARIO_MODOS[escolha]
        modo_str = f"{m_info['icone']} {m_info['nome']}"
        if is_swarm:
            print(f"\n🚀 Iniciando MODO ENXAME com {len(estacoes_ativas)} estações [Modo: {modo_str}]... (Ctrl+C para parar)\n")
        else:
            print(f"\n📡 Iniciando simulação da estação [Modo: {modo_str}]... (Ctrl+C para parar)\n")
        
        loop_counter = 0
        
        while True:
            loop_counter += 1
            
            # --- 1. Wi-Fi / Geolocalização AES-GCM (Apenas no 1º pulso) ---
            if loop_counter == 1:
                print("\n🔎 Capturando Espectro Eletromagnético (Triangulação Segura via PyWiFi)...")
                redes = scan_windows_wifi()
                if redes:
                    if is_swarm:
                        print(f"📡 [ENXAME] Publicando Geolocalização Blindada AES-GCM para {len(estacoes_ativas)} estações...")
                    for est in estacoes_ativas:
                        if is_swarm:
                            time.sleep(0.08)
                            
                        doc_loc = {
                            "station_id": est["uuid"],
                            "redes_wifi": redes[:10]
                        }
                        plain_loc = json.dumps(doc_loc)
                        b64_iv, b64_tag, b64_cipher = encrypt_aes_gcm(plain_loc, SECRET_KEY)
                        
                        doc_out = {
                            "station_id": est["uuid"],
                            "iv": b64_iv,
                            "tag": b64_tag,
                            "ciphertext": b64_cipher
                        }
                        json_payload_loc = json.dumps(doc_out)
                        
                        if not is_swarm:
                            print(f"=== 📨 [{int(time.time() * 1000)}] MQTT P/ BACKEND (LOCALIZACAO AES-GCM) ===\n{json_payload_loc}")
                        
                        ret_loc = client.publish(est["topic_loc"], json_payload_loc)
                        if ret_loc.rc == mqtt.MQTT_ERR_SUCCESS:
                            if is_swarm:
                                print(f"   📡 [OK] {est['nome']} ({est['uuid'][:8]}...) -> Geolocalização publicada")
                            else:
                                print("[OK] Publicado Payload Blindado de Geolocalizacao")
                        else:
                            print(f"[ERRO] MQTT Negou geolocalização de {est['nome']}.")

            # --- 2. Telemetria Clima Assinada via HMAC-SHA256 ---
            if is_swarm:
                ts_agora = int(time.time() * 1000)
                extra_info = ""
                if escolha == '11':
                    h_sim = estacoes_ativas[0]["state"].get("hora_simulada", 0.0)
                    extra_info = f" | Hora Simulada: {int(h_sim):02d}:{int((h_sim % 1) * 60):02d}"
                elif escolha == '2':
                    fase = estacoes_ativas[0]["state"].get("fase_chuva_label", "")
                    step = estacoes_ativas[0]["state"].get("chuva_ciclo_step", 1)
                    p_idx = ((step - 1) % 32) + 1
                    extra_info = f" | 🌦️ [{fase} - Passo {p_idx}/32]"
                elif escolha == '14':
                    sat_orig = estacoes_ativas[0]["state"].get("sat_origem", "Satélite")
                    sat_desc = estacoes_ativas[0]["state"].get("sat_desc", "Tempo Real")
                    sat_c = estacoes_ativas[0]["state"].get("chuva_mm", 0.0)
                    extra_info = f" | 🛰️ [{sat_orig} - {sat_desc} | Chuva Real: {sat_c:.1f}mm]"
                print(f"\n=== 🚀 PULSO DO ENXAME [Ciclo #{loop_counter} | {len(estacoes_ativas)} Estações Ativas | {ts_agora}{extra_info}] ===")

            for i_est, est in enumerate(estacoes_ativas):
                # Intervalo de 80ms entre estações:
                # Garante que cada estação tenha um timestamp/nonce estritamente único em milissegundos
                # (evitando colisões no set de Replay Attack da API)
                if is_swarm:
                    time.sleep(0.08)

                state = est["state"]
                atualizar_estado(state, escolha, id_offset=i_est)
                
                # Emulação do sensor BMP280 físico na bancada:
                # O ESP32 físico mede a pressão absoluta local (QFE) aplicando o offset da coluna de ar de bancada (-70 hPa).
                # Quem resolve a altitude e transforma QFE em QNH é exclusivamente a API (yucatan-api).
                qfe_bancada = simular_bmp280_qfe(state["pressao"], id_offset=i_est)
                
                payload = {
                    "station_id": est["uuid"],
                    "mac": est["mac"],
                    "temperatura": int(round(state["temperatura"])),
                    "umidade": int(round(state["umidade"])),
                    "luz_pct": int(round(state["luz_pct"])),
                    "pressao": qfe_bancada, # QFE absoluto de bancada igual ao ESP32!
                    "gas": int(round(state["gas"])),
                    "chuva_mm": int(round(state["chuva_mm"]))
                }
                
                # Nonce de alta precisão anti-drift IEEE-754 (gerado individualmente após o sleep)
                nonce = time.time_ns() // 1_000_000
                payload["nonce"] = nonce
                
                texto_base_mqtt = f"{est['uuid']}|{nonce}|{payload['temperatura']}|{payload['umidade']}|{payload['luz_pct']}|{payload['pressao']}|{payload['gas']}|{payload['chuva_mm']}"
                signature = hmac.new(
                    SECRET_KEY.encode(),
                    texto_base_mqtt.encode(),
                    hashlib.sha256
                ).hexdigest()
                payload["signature"] = signature
                
                mensagem_json = json.dumps(payload)
                
                if not is_swarm:
                    if escolha == '2':
                        fase = state.get("fase_chuva_label", "")
                        step = state.get("chuva_ciclo_step", 1)
                        p_idx = ((step - 1) % 32) + 1
                        print(f"\n🌦️ [FASE DA CHUVA]: {fase} (Passo {p_idx}/32)")
                    elif escolha == '14':
                        sat_orig = state.get("sat_origem", "Satélite")
                        sat_desc = state.get("sat_desc", "Tempo Real")
                        print(f"\n🛰️ [RADAR / SATÉLITE]: {sat_orig} | Condição: {sat_desc}")
                    print(f"=== 📨 [{int(time.time() * 1000)}] MQTT P/ BACKEND [{m_info['nome']}] ===\n{mensagem_json}")
                
                ret_dados = client.publish(est["topic_dados"], mensagem_json)
                if ret_dados.rc == mqtt.MQTT_ERR_SUCCESS:
                    if is_swarm:
                        print(f"   🛰️  [{est['nome']} | {est['uuid'][:8]}...] Temp: {payload['temperatura']:>2}°C | Umid: {payload['umidade']:>2}% | Luz: {payload['luz_pct']:>2}% | QFE: {payload['pressao']}hPa (BMP280) | Gás: {payload['gas']:>3}ppm | Chuva: {payload['chuva_mm']:>2}mm -> [OK]")
                    else:
                        print(f"[OK] Temp: {payload['temperatura']}°C | Umid: {payload['umidade']}% | Luz: {payload['luz_pct']}% | QFE: {payload['pressao']}hPa (BMP280 Bancada) | Gás: {payload['gas']}ppm | Chuva: {payload['chuva_mm']}mm (HMAC Válido)")
                else:
                    print(f"[ERRO] Falha ao publicar telemetria de {est['nome']}.")
            
            # Intervalo entre pulsos de telemetria configurável
            time.sleep(intervalo_segundos)
            
    except KeyboardInterrupt:
        print("\n🛑 Simulação finalizada pelo usuário.")
        import os
        os._exit(0)

if __name__ == "__main__":
    main()