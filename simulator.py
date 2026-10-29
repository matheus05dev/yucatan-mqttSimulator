import json
import time
import subprocess
import random
import os
import hmac
import hashlib
import base64
import uuid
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
        print(f" [+] 🆕 Criar nova estação (Estação {proximo_id})")
        print(" [M] ✍️  Digitar UUID manualmente")
        
        while True:
            opcao = input(f"\n➡️  Selecione a estação (1-{len(estacoes)}), '+' para nova ou 'M' [Padrão: 1]: ").strip()
            if not opcao:
                opcao = "1"
            
            # Verifica se digitou o número de uma estação existente
            if opcao.isdigit():
                num = int(opcao)
                est_selecionada = next((e for e in estacoes if e["id"] == num), None)
                if est_selecionada:
                    # Atualiza o arquivo padrão de config para compatibilidade
                    with open(ARQUIVO_CONFIG, "w", encoding="utf-8") as f:
                        f.write(est_selecionada["uuid"])
                    print(f"✅ Conectando como {est_selecionada['nome']} [UUID: {est_selecionada['uuid']}]")
                    return est_selecionada["uuid"]
                elif num == proximo_id:
                    opcao = "+"
                else:
                    print(f"❌ Estação {num} não encontrada. Escolha entre 1 e {len(estacoes)} ou '+' para criar nova.")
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
                return novo_uuid
                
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
                return custom_id
    else:
        # Primeiro boot absoluto sem nenhuma estação existente
        print("⚠️ Nenhuma estação cadastrada! Criando Estação 1 inicial...")
        novo_uuid = str(uuid.uuid4())
        estacoes = [{"id": 1, "nome": "Estação 1", "uuid": novo_uuid}]
        salvar_estacoes(estacoes)
        with open(ARQUIVO_CONFIG, "w", encoding="utf-8") as f:
            f.write(novo_uuid)
        print(f"🎉 Estação 1 criada na ROM: {novo_uuid}")
        return novo_uuid


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print("✅ Conectado ao Broker MQTT!")
    else:
        print(f"❌ Falha ao conectar. Código: {reason_code}")

def exibir_menu():
    print("\n" + "="*50)
    print("🌦️  SIMULADOR DE CLIMA MQTT - YACUTAN 🌦️")
    print("="*50)
    print("Selecione o modo de clima que deseja simular:")
    print("1 - ☀️  Estável e Agradável (25°C, Variações normais)")
    print("2 - 🌧️  Chovendo (Temp caindo, umidade e chuva subindo, luz baixa)")
    print("3 - ❄️  Frio Intenso (Temperaturas baixas, clima seco)")
    print("4 - 🌡️  Quente Esfriando (Inicia em 35°C e vai despencando gradualmente)")
    
    escolha = ""
    while escolha not in ['1', '2', '3', '4']:
        escolha = input("\n➡️  Digite o número da sua escolha (1-4): ").strip()
    return escolha

def main():
    # 🌟 Seleção e provisionamento da identidade da estação
    station_id = provisionar_estacao()
    mac_address = get_mac_address()
    
    escolha = exibir_menu()
    
    TOPIC_DADOS = f"estacao/{station_id}/dados"
    TOPIC_LOC = f"estacao/{station_id}/localizacao"
    
    # Estado inicial base
    state = {
        "temperatura": 25.0,
        "umidade": 60,
        "luz_pct": 80,
        "pressao": 1013,
        "gas": 0,
        "chuva_mm": 0.0
    }
    
    # Ajustar estado inicial de acordo com a escolha
    if escolha == '2':
        state["temperatura"] = 22.0
        state["umidade"] = 90
        state["luz_pct"] = 30
        state["chuva_mm"] = 5.0
    elif escolha == '3':
        state["temperatura"] = 12.0
        state["umidade"] = 45
        state["luz_pct"] = 50
    elif escolha == '4':
        state["temperatura"] = 35.0
        state["umidade"] = 40
        state["luz_pct"] = 90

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
        modos = {'1': 'Estável', '2': 'Chuvoso', '3': 'Frio', '4': 'Esfriando'}
        print(f"\n📡 Iniciando simulação da estação [Modo: {modos[escolha]}]... (Ctrl+C para parar)\n")
        
        loop_counter = 0
        
        while True:
            # Lógica de atualização (progressiva) para cada "loop/tick" da estação
            loop_counter += 1
            
            if escolha == '1': # Estável
                state["temperatura"] += random.uniform(-0.5, 0.5)
                state["umidade"] += random.randint(-2, 2)
                state["luz_pct"] += random.randint(-3, 3)
                
            elif escolha == '2': # Chovendo
                state["temperatura"] += random.uniform(-0.3, 0.1)  # Tende a cair
                state["umidade"] += random.randint(-1, 3)        # Tende a subir
                state["luz_pct"] += random.randint(-5, 0)        # Tende a escurecer
                state["chuva_mm"] += random.uniform(1.0, 5.5)    # Chuva acumulando gradualmente
                
            elif escolha == '3': # Frio
                state["temperatura"] += random.uniform(-0.2, 0.2)
                state["umidade"] += random.randint(-1, 1)
                
            elif escolha == '4': # Quente esfriando
                if state["temperatura"] > 18.0:
                    state["temperatura"] -= random.uniform(0.5, 1.5) # Cai consideravelmente a cada ciclo
                state["umidade"] += random.randint(1, 4)           # Umidade aumenta conforme esfria
                state["luz_pct"] -= random.randint(1, 3)           # Fica mais escuro
            
            # === Limitadores de Segurança Computacionais ===
            state["temperatura"] = max(-10.0, min(50.0, state["temperatura"]))
            state["umidade"] = max(0, min(100, state["umidade"]))
            state["luz_pct"] = max(0, min(100, state["luz_pct"]))
            # Teto abaixo do limite físico da API (500 mm), senão ela descarta todos os pacotes
            state["chuva_mm"] = min(state["chuva_mm"], 450.0)
            
            # Pressão varia minimamente o tempo todo
            state["pressao"] += random.randint(-2, 2)
            state["pressao"] = max(900, min(1100, state["pressao"]))
            
            # Gás pode ter variações pontuais aleatórias ou ser 0
            state["gas"] = random.choice([0, 0, 0, random.randint(10, 50)])
            
            # Gerando a string do Payload de envio no JSON requerido
            payload = {
                "station_id": station_id,
                "mac": mac_address,
                "temperatura": int(state["temperatura"]),
                "umidade": int(state["umidade"]),
                "luz_pct": int(state["luz_pct"]),
                "pressao": int(state["pressao"]),
                "gas": state["gas"],
                "chuva_mm": int(state["chuva_mm"]) # Igual ao C++, convertemos pra INT finalizado
            }
            
            # --- Adicionado: Escaneia o Wi-Fi Real do PC Nativamente apenas 1 vez ---
            if loop_counter == 1:
                print("\n🔎 Capturando Espectro Eletromagnético (Triangulacao Segura via PyWiFi)...")
                redes = scan_windows_wifi()
                if redes:
                    doc_loc = {
                        "station_id": station_id,
                        "redes_wifi": redes[:10]
                    }
                    plain_loc = json.dumps(doc_loc)
                    b64_iv, b64_tag, b64_cipher = encrypt_aes_gcm(plain_loc, SECRET_KEY)
                    
                    doc_out = {
                        "station_id": station_id,
                        "iv": b64_iv,
                        "tag": b64_tag,
                        "ciphertext": b64_cipher
                    }
                    json_payload_loc = json.dumps(doc_out)
                    
                    print(f"=== 📨 [{int(time.time() * 1000)}] MQTT P/ BACKEND (LOCALIZACAO AES-GCM) ===\n{json_payload_loc}")
                    
                    ret_loc = client.publish(TOPIC_LOC, json_payload_loc)
                    if ret_loc.rc == mqtt.MQTT_ERR_SUCCESS:
                        print("[OK] Publicado Payload Blindado de Geolocalizacao")
                    else:
                        print("[ERRO] MQTT Negou o pacote de geolocalizacao.")
            
            # --- Adicionado: Nonce e Assinatura HMAC ---
            # Mimica a extração de precisão bruta do gettimeofday no ESP (Sem drift IEEE-754)
            nonce = time.time_ns() // 1_000_000
            payload["nonce"] = nonce
            
            # A string-base pura do clima (agora desvinculada do Wi-Fi)
            texto_base_mqtt = f"{station_id}|{nonce}|{payload['temperatura']}|{payload['umidade']}|{payload['luz_pct']}|{payload['pressao']}|{payload['gas']}|{payload['chuva_mm']}"
            
            signature = hmac.new(
                SECRET_KEY.encode(),
                texto_base_mqtt.encode(),
                hashlib.sha256
            ).hexdigest()
            payload["signature"] = signature
            
            mensagem_json = json.dumps(payload)
            
            print(f"=== 📨 [{int(time.time() * 1000)}] MQTT P/ BACKEND ===\n{mensagem_json}")
            
            ret_dados = client.publish(TOPIC_DADOS, mensagem_json)
            if ret_dados.rc == mqtt.MQTT_ERR_SUCCESS:
                print("[OK] Publicado Payload Seguro (RNG Nonce + Full HMAC)")
            else:
                print("[ERRO] MQTT Negou o pacote.")
            
            # Fica em estado vegetativo aguardando próximo pulso
            time.sleep(10)
            
    except KeyboardInterrupt:
        print("\n🛑 Simulação finalizada pelo usuário.")
        # os._exit força o Kernel a matar o Python na hora, ignorando Thread Joins chatos
        import os
        os._exit(0)

if __name__ == "__main__":
    main()