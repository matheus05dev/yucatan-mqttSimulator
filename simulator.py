import json
import time
import subprocess
import random
import os
import requests
import hmac
import hashlib
from dotenv import load_dotenv

import paho.mqtt.client as mqtt

load_dotenv() # Carrega as variáveis do arquivo .env

# Configurações do MQTT
BROKER = "localhost" # Modifique se o broker não estiver rodando na sua máquina
PORT = 1883

API_URL = "http://127.0.0.1:8000/stations/"
ARQUIVO_CONFIG = "estacao_config.txt"
SECRET_KEY = os.getenv("HARDWARE_SECRET_TOKEN") # Chave p/ assinatura HMAC

if not SECRET_KEY:
    print("❌ ERRO CRÍTICO: 'HARDWARE_SECRET_TOKEN' não encontrado no arquivo .env!")
    exit(1)

def scan_windows_wifi():
    """ Escaneia BSSIDs (MACs) e Sinal do Windows. """
    redes = []
    try:
        # Pega do Windows (Inglês ou Português local)
        output = subprocess.check_output("netsh wlan show networks mode=bssid", shell=True, text=True, errors="replace")
    except Exception:
        return []
    
    current_bssid = None
    for line in output.split('\n'):
        line = line.strip()
        if "BSSID" in line:
            parts = line.split(":", 1)
            if len(parts) > 1:
                current_bssid = parts[1].strip()
        elif "Sinal" in line or "Signal" in line:
            parts = line.split(":", 1)
            if len(parts) > 1:
                sinal_str = parts[1].strip().replace("%", "")
                try:
                    sinal_pct = int(sinal_str)
                    sinal_dbm = (sinal_pct // 2) - 100
                    if current_bssid:
                        redes.append({
                            "macAddress": current_bssid,
                            "signalStrength": sinal_dbm
                        })
                        current_bssid = None
                except ValueError:
                    pass
    return redes

def provisionar_estacao():
    # 1. Verifica se já temos o UUID salvo localmente
    if os.path.exists(ARQUIVO_CONFIG):
        with open(ARQUIVO_CONFIG, "r", encoding="utf-8") as f:
            station_id = f.read().strip()
            print(f"✅ Estação já registrada! Usando UUID recuperado: {station_id}")
            return station_id
            
    # 2. Se não existir, avisa a API que uma nova estação acabou de ser ligada no mundo
    print("⚠️ Primeiro boot! Registrando nova estação automaticamente na API Yacutan...")
    payload_nova_estacao = {
        "name": f"Estação Simulador {random.randint(100, 999)}",
        "latitude": -23.55052,
        "longitude": -46.633309
    }
    
    try:
        resposta = requests.post(API_URL, json=payload_nova_estacao)
        
        if resposta.status_code in (200, 201):
            dados = resposta.json()
            station_id = dados["id"]
            
            # 3. Salva no textinho (Para o ESP32 real, seria salvo na memória EEPROM)
            with open(ARQUIVO_CONFIG, "w", encoding="utf-8") as f:
                f.write(str(station_id))
                
            print(f"🎉 Registrado com sucesso! Novo UUID: {station_id}")
            return station_id
        else:
            print("❌ Erro ao registrar estação na API! Status:", resposta.status_code)
            exit()
    except Exception as e:
        print("❌ Erro ao conectar na API! Servidor Uvicorn está online?", e)
        exit()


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
    escolha = exibir_menu()
    
    # 🌟 Pegando o UUID automaticamente! 
    station_id = provisionar_estacao()
    TOPIC = f"estacao/{station_id}/dados"
    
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
            
            # Pressão varia minimamente o tempo todo
            state["pressao"] += random.randint(-2, 2)
            state["pressao"] = max(900, min(1100, state["pressao"]))
            
            # Gás pode ter variações pontuais aleatórias ou ser 0
            state["gas"] = random.choice([0, 0, 0, random.randint(10, 50)])
            
            # Gerando a string do Payload de envio no JSON requerido
            payload = {
                "station_id": station_id,
                "temperatura": round(state["temperatura"], 1),
                "umidade": int(state["umidade"]),
                "luz_pct": int(state["luz_pct"]),
                "pressao": int(state["pressao"]),
                "gas": state["gas"],
                "chuva_mm": int(state["chuva_mm"]) # Igual ao C++, convertemos pra INT finalizado
            }
            
            # --- Adicionado: Nonce e Assinatura HMAC (Espelha o ESP32) ---
            nonce = int(time.time() * 1000)
            payload["nonce"] = nonce
            
            wifi_str = ""
            # --- Adicionado: Escaneia o Wi-Fi Real do PC Nativamente apenas 1 vez ---
            if loop_counter == 1:
                payload["redes_wifi"] = scan_windows_wifi()
                
                # Montamos a string de wifi dinamicamente (mesma ordem do array)
                for rede in payload["redes_wifi"]:
                    wifi_str += f"|{rede['macAddress']}|{rede['signalStrength']}"
            
            # A base do texto deve usar os mesmos valores da telemetria e o wifi appends
            texto_base_mqtt = f"{station_id}|{nonce}|{payload['temperatura']}|{payload['umidade']}|{payload['luz_pct']}|{payload['pressao']}|{payload['gas']}|{payload['chuva_mm']}{wifi_str}"
            
            signature = hmac.new(
                SECRET_KEY.encode(),
                texto_base_mqtt.encode(),
                hashlib.sha256
            ).hexdigest()
            payload["signature"] = signature
            
            mensagem_json = json.dumps(payload)
            client.publish(TOPIC, mensagem_json)
            
            print(f"[{time.strftime('%H:%M:%S')}] {mensagem_json}")
            
            # Fica em estado vegetativo aguardando próximo pulso
            time.sleep(5)
            
    except KeyboardInterrupt:
        print("\n🛑 Simulação finalizada pelo usuário.")
    finally:
        client.loop_stop()
        client.disconnect()

if __name__ == "__main__":
    main()