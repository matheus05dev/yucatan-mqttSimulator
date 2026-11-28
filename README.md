# 🌦️ Yucatan MQTT Simulator & Red-Team Suite

> Gêmeo Digital (*Digital Twin*) multi-estação em Python do microcontrolador **ESP32** e suíte de testes de intrusão (**Red-Team IoT**) para validação de telemetria, enxame de microclimas, geolocalização Wi-Fi via kernel (`pywifi` / `netsh` / `airport`) e auditoria das defesas Zero-Trust da **Yucatan API**.

---

## 🎯 Escopo & Os 2 Módulos do Repositório

Este repositório cumpre dois papéis complementares no ecossistema **Yucatan** (UNIP Sorocaba - Projeto e Desenvolvimento 2):

1. **`simulator.py` (Gêmeo Digital Multi-Estação & Enxame do ESP32)**:
   * Emula com fidelidade bit-a-bit o comportamento do firmware C++ (`estacao.cpp`) sem exigir a placa física conectada na porta USB.
   * **Gestão Multi-Estação & Modo Enxame (`estacoes.json` / `[T]`)**: Permite operar uma estação individual ou disparar simultaneamente as 4 estações temáticas do cluster (*Kukulkán*, *Chaac*, *Ixchel* e *Itzamná*), cada qual com seu próprio `UUID`, MAC derivado (`52:XX:...`), assinatura `HMAC-SHA256` e pacote de localização `AES-256-GCM` independente.
   * **Captura RF Multiplataforma (`pywifi` / `nmcli` / `airport` / Preset Calibrado) + Filtro GDOP (`0xFD`) + Min-Heap $O(N \log K)$**: Varre os BSSIDs e RSSIs reais em `dBm`, aplica a deduplicação MAC (`0xFD` bitmask com teto de 64 APs), seleciona o Top-10 via `heapq.nlargest` e publica cifrado em **`AES-256-GCM`** no tópico `estacao/{UUID}/localizacao`.
   * **14 Motores de Biosimulação Climática & Cadência Configurável (2s, 5s, 10s)**: Gera séries temporais contínuas (Estável, Ciclo da Chuva, Frio Polar, Frente Fria, Temporal Severo, Onda de Calor, Pico de Gases MQ-135, Pós-Chuva, Sereno Noturno, Enxame Multi-Bioma, Ciclo Diurno 24h, Edge Cases P5, Alerta de Frio e o novo **Modo 14: Fusão Solo-Satélite Live 100% Real**) assinadas com **`HMAC-SHA256`** e `nonce` monotônico (`time.time_ns() // 1_000_000`). O Modo 14 consulta a OpenWeatherMap API oficial no Campus UNIP Sorocaba com dados meteorológicos vivos, sem gerar chuva inventada.
   * **Emulação Fiel do BMP280 (Taxa de Bancada QFE)**: Todas as estações transmitem a pressão absoluta local (**QFE** em hPa) aplicando a taxa de coluna de ar de bancada (`-70 hPa`), espelhando com precisão o sensor físico BMP280 do ESP32 (~`942 hPa`) e delegando o cálculo hipsométrico de **QNH** à API do Yucatan.

2. **`ataque_mqtt.py` (Arsenal Red-Team / Pentest IoT)**:
   * Ferramenta interativa de estresse cibernético construída para atacar o broker Mosquitto com **6 vetores reais de invasão IoT** (MITM com chave vazada, MITM sem chave, Replay Attack temporal, Bit-Flipping `^ 0xFF` em `AES-256-GCM`, Spam Ghost de exaustão de banco e Sniffer/Spoofing de ID), comprovando ao vivo a eficácia do *Silent Drop* da API.

---

## 📂 Estrutura do Repositório

```text
yucatan-mqttSimulator/
├── simulator.py            # Gêmeo Digital (12 motores climáticos + Modo Enxame + pywifi + AES-GCM + HMAC)
├── ataque_mqtt.py          # Arsenal Red-Team com 6 ataques contra o Broker/API
├── estacoes.json           # Registro persistente das estações do cluster (UUIDs e nomes)
├── estacao_config.txt      # Compatibilidade de identidade unitária do primeiro boot
├── .env.example            # Template da chave secreta compartilhada
├── requirements.txt        # Dependências (paho-mqtt, pywifi, cryptography, python-dotenv, colorama)
└── docs/                   # Manuais técnicos, física de simulação e provas de segurança
```

---

## ⚡ Quickstart (Como Rodar em 3 Minutos)

### 1. Pré-requisitos
* **Broker MQTT (Mosquitto)** rodando em `localhost:1883` e **`yucatan-api`** ativa em `localhost:8000`.
* Placa Wi-Fi habilitada no computador host (ou uso automático do preset georreferenciado de fallback).

### 2. Configurar Ambiente e `.env`
```powershell
# 1. Criar e ativar o ambiente virtual
py -3.12 -m venv venv
venv\Scripts\activate

# 2. Instalar dependências
pip install -r requirements.txt

# 3. Criar o arquivo .env a partir do exemplo
Copy-Item .env.example .env
```

Configure no `.env` exatamente o mesmo token definido na API e no ESP32:
```ini
HARDWARE_SECRET_TOKEN="sua_chave_secreta_compartilhada"
```

### 3. Executar o Simulador ou o Arsenal Red-Team
```powershell
# Rodar o Gêmeo Digital (escolha uma estação ou [T] Enxame, cadência 2s/5s/10s e modos 1 a 12)
python simulator.py

# Rodar a Suíte de Ataques IoT (escolha entre os ataques 1 a 6 no menu)
python ataque_mqtt.py
```

---

## 📡 Contratos das 2 Vias de Comunicação MQTT

### Via 1: Tópico de Geolocalização Blindada (`estacao/{UUID}/localizacao`)
Disparado exclusivamente na ignição do script (`loop_counter == 1`) para cada estação ativa, com `IV` criptográfico único de 12 bytes (`os.urandom(12)`):
```json
{
  "station_id": "efb9a3b2-82b7-48af-9a22-925b2bfb96d1",
  "iv": "kkg8NZmw7CdAbDoj",
  "tag": "2x1weHJLwpIrx7/fq9R3nA==",
  "ciphertext": "mpUDVTCVZ1V65ccUG93QV28mfojmwJ7RUDS..."
}
```

### Via 2: Tópico de Telemetria Assinada (`estacao/{UUID}/dados`)
Disparado continuamente na cadência escolhida (`2s`, `5s` ou `10s`) com assinatura `HMAC-SHA256`:
```json
{
  "station_id": "efb9a3b2-82b7-48af-9a22-925b2bfb96d1",
  "mac": "50:BB:B5:9C:A3:3C",
  "temperatura": 22.0,
  "umidade": 88,
  "luz_pct": 28,
  "pressao": 1011,
  "gas": 0,
  "chuva_mm": 12.0,
  "nonce": 1760643912450,
  "signature": "6b1c9ea804c0771e7a5fb043090ec2dd465607019bf..."
}
```

---

## 📚 Documentação Técnica Aprofundada (`/docs`)

1. [**`01_Motores_Biosimulacao_e_Fisica.md`**](docs/01_Motores_Biosimulacao_e_Fisica.md) - Modelagem estocástica dos 12 modos climáticos, cadência configurável, travas de domínio físico (*Clamping*) e aritmética de nonce sem drift IEEE 754 (`time_ns`).
2. [**`02_Base_Geolocalizacao_e_Captura_RF_PyWiFi.md`**](docs/02_Base_Geolocalizacao_e_Captura_RF_PyWiFi.md) - Base da Geolocalização no Simulador: drivers multiplataforma (`pywifi`, `nmcli`, `airport`), filtro de deduplicação GDOP (`0xFD` bitmask), `heapq.nlargest` $O(N \log K)$ e criptografia `AESGCM`.
3. [**`03_Arsenal_RedTeam_e_Provas_Logicas.md`**](docs/03_Arsenal_RedTeam_e_Provas_Logicas.md) - Documentação completa do `ataque_mqtt.py`: dissecação dos 6 ataques cibernéticos e a Tabela-Verdade provando como a API neutraliza cada vetor.
