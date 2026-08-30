/**
 * Pré-visualização das quatro peças de uma mensagem.
 *
 * O MVP não integra gateway: o botão mostra o que *seria* enviado por e-mail,
 * SMS e WhatsApp, mais o roteiro que o servidor segue ao telefone. Cada peça é
 * renderizada no formato do seu canal, porque conferir um SMS num parágrafo de
 * e-mail não revela que ele estourou os 160 caracteres.
 */

import { useState } from 'react'
import type { Preview } from '../lib/api'
import { Abas, Aviso, Pilula } from './ui'

const LIMITE_SMS = 160

const ROTULOS: Record<string, string> = {
  EMAIL: 'E-mail',
  SMS: 'SMS',
  WHATSAPP: 'WhatsApp',
  TELEFONE: 'Ligação',
}

export function PreviewMensagens({ preview }: { preview: Preview }) {
  const canais = preview.mensagens.map((m) => m.canal)
  const [ativa, setAtiva] = useState(canais[0] ?? 'EMAIL')
  const mensagem = preview.mensagens.find((m) => m.canal === ativa)

  return (
    <div className="pilha">
      <Aviso tom="alerta" titulo="Nada foi enviado">
        {preview.aviso}
      </Aviso>

      <div className="linha linha--entre">
        <Abas
          ativa={ativa}
          aoTrocar={setAtiva}
          abas={canais.map((c) => ({ chave: c, rotulo: ROTULOS[c] ?? c }))}
        />
        {preview.gerado_por_ia ? (
          <Pilula tom="acento">redigido por claude-sonnet-5</Pilula>
        ) : (
          <Pilula tom="neutra">template padrão</Pilula>
        )}
      </div>

      {mensagem && (
        <div>
          {mensagem.destino && (
            <p className="texto-pequeno texto-fraco" style={{ marginBottom: 'var(--e2)' }}>
              Para: <span className="mono">{mensagem.destino}</span>
            </p>
          )}

          {ativa === 'EMAIL' && (
            <>
              {mensagem.assunto && (
                <p style={{ marginBottom: 'var(--e2)' }}>
                  <strong>Assunto:</strong> {mensagem.assunto}
                </p>
              )}
              <div
                className="preview-email"
                // O corpo do e-mail vem do backend, gerado por template próprio
                // ou pelo agente com schema restrito a <p> e <strong>.
                dangerouslySetInnerHTML={{ __html: mensagem.corpo }}
              />
            </>
          )}

          {ativa === 'SMS' && (
            <>
              <div className="preview-sms">{mensagem.corpo}</div>
              <p
                className={`contador-sms ${
                  mensagem.corpo.length > LIMITE_SMS ? 'contador-sms--estourado' : ''
                }`}
                style={{ marginTop: 'var(--e2)' }}
              >
                {mensagem.corpo.length}/{LIMITE_SMS} caracteres
                {mensagem.corpo.length > LIMITE_SMS
                  ? ' — acima do limite, a operadora cobraria duas mensagens'
                  : ''}
              </p>
            </>
          )}

          {ativa === 'WHATSAPP' && (
            <div className="preview-whatsapp">
              <div className="preview-whatsapp__balao">{mensagem.corpo}</div>
            </div>
          )}

          {ativa === 'TELEFONE' && (
            <div className="preview-roteiro">{mensagem.corpo}</div>
          )}
        </div>
      )}
    </div>
  )
}
