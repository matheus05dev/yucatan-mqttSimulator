# 🌦️ Simulador de Clima MQTT - Yucatan

Um simulador virtual em Python focado em emular o comportamento de um microcontrolador **ESP32** atuando como uma estação meteorológica inteligente. Ele foi desenvolvido para facilitar os testes da **API Yacutan**, gerando métricas de clima dinâmicas e realistas, sem a necessidade de um hardware físico conectado o tempo todo!

## 🚀 Funcionalidades Principais

- **Handshake IoT (Auto-Provisionamento Automático):** A estação tem "memória"! Na primeira vez que você rodar o script, ela se auto-registra via HTTP na API do backend, resgata um UUID e guarda de forma persistente. Nos relights seguintes, ela usa o mesmo UUID. Se você apagar os registros, ela cria um novo do zero (Exatamente assim como dispositivos Smart Home).
- **Envio Ativo via MQTT:** Publica consistentemente dados via MQTT para o Mosquitto no tópico customizado `estacao/{UUID}/dados`.
- **4 Motores de Biosimulação:** Chega de testes com valores chatos fixos. Você decide qual tipo de clima injetar na rede:
  1. ☀️ **Estável e Agradável:** Variações realistas e pacíficas (~25°C).
  2. 🌧️ **Chovendo:** Umidade vai subindo, chuva acumula, luz diminui e a temperatura cai.
  3. ❄️ **Frio Intenso:** Temperaturas baixas, clima bem mais seco.
  4. 🌡️ **Quente Esfriando:** Inicia no escaldante 35°C e despenca gradualmente para acompanhar quedas bruscas de temperatura.
- **Limitadores de Realidade:** A física do jogo foi programada. Você não terá cenários bizarros que dariam problema nos gráficos (como umidade < 0% ou luz > 100%).
- **Digital Twin Realista (Segurança e Geolocalização):** 
  - 🔐 Simula com perfeição as assinaturas HMAC-SHA256 usadas no Firmware C++ em produção para bloquear ataques hackers.
  - 📍 Geolocalização dinâmica! Na inicialização, captura os BSSIDs do próprio Windows nativamente para triangular 100% via Wi-Fi pela Google Geolocation API do backend, replicando exatamente o Hardware ESP32 operando num terreno externo.

## 🛠️ Como Instalar e Rodar

1. **Requisitos:**
   Garanta que você tem o Mosquitto (Broker MQTT) rodando em background (na máquina ou via Docker) e a **API Yacutan** operando em `127.0.0.1:8000`.

2. **Configuração das Variáveis de Ambiente:**
   Crie um `.env` na raiz do projeto copiando a estrutura do `.env.example`, provendo a `HARDWARE_SECRET_TOKEN` igual a usada em backend e no firmware.
   
3. **Instalando as dependências do Simulador:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Rodando a Estação Virtual:**
   ```bash
   python simulator.py
   ```

## 📡 Estrutura de Comunicação (Payload)

Quando o simulador publicar a mensagem no tópico, ele usa EXATAMENTE o mesmo JSON requirido pela API e idêntico ao gerado em C++ pelo ESP32. Exemplo do que trafega na rede (a rede Wi-Fi é enviada apenas no 1º ping da estação para geolocalização):

```json
{
    "station_id": "efb9a3b2-82b7-48af-9a22-925b2bfb96d1",
    "temperatura": 22.4,
    "umidade": 88,
    "luz_pct": 28,
    "pressao": 1011,
    "gas": 0,
    "chuva_mm": 12,
    "nonce": 1789677090850,
    "redes_wifi": [
        {"macAddress": "00:14:22:01:23:45", "signalStrength": -65},
        {"macAddress": "66:77:88:99:aa:bb", "signalStrength": -70}
    ],
    "signature": "6b1c9ea804c0771e7a5fb043090ec2dd465607019bf..."
}
```

## ⚙️ Limpando a Identidade da Estação (Hard Reset)
Se quiser simular como se você tivesse comprado uma estação meteorológica novinha na caixa e ligado na tomada:
Basta deletar o arquivo oculto de texto chamado `estacao_config.txt` criado localmente. No próximo `python simulator.py`, ele irá gerar uma nova identidade fresca!

---

*Feito para acelerar o desenvolvimento do projeto **Yacutan**! 💙*

🔗 **Repositório da API Principal:** [matheus05dev/yacutan-api](https://github.com/matheus05dev/yacutan-api)
