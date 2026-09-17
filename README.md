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

## 🛠️ Como Instalar e Rodar

1. **Requisitos:**
   Garanta que você tem o Mosquitto (Broker MQTT) rodando em background (na máquina ou via Docker) e a **API Yacutan** operando em `127.0.0.1:8000`.

2. **Instalando as dependências do Simulador:**
   ```bash
   pip install paho-mqtt requests
   ```

3. **Rodando a Estação Virtual:**
   ```bash
   python simulator.py
   ```

## 📡 Estrutura de Comunicação (Payload)

Quando o simulador publicar a mensagem no tópico, ele usa EXATAMENTE o mesmo JSON requirido pela API. Exemplo do que trafega na rede:

```json
{
    "temperatura": 22.4,
    "umidade": 88,
    "luz_pct": 28,
    "pressao": 1011,
    "gas": 0,
    "chuva_mm": 12.35
}
```

## ⚙️ Limpando a Identidade da Estação (Hard Reset)
Se quiser simular como se você tivesse comprado uma estação meteorológica novinha na caixa e ligado na tomada:
Basta deletar o arquivo oculto de texto chamado `estacao_config.txt` criado localmente. No próximo `python simulator.py`, ele irá gerar uma nova identidade fresca!

---

*Feito para acelerar o desenvolvimento do projeto **Yacutan**! 💙*

🔗 **Repositório da API Principal:** [matheus05dev/yacutan-api](https://github.com/matheus05dev/yacutan-api)
