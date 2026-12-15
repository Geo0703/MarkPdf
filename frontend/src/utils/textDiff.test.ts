import { describe, expect, it } from 'vitest';
import { calcularDiffBlocos, calcularDiffPalavras, contarTarjasLgpd } from './textDiff';
import type { BlocoLayout } from '../db/database';
import type { BlocoEditavel } from './blockMarkdown';

describe('textDiff (RF-07 e RF-08)', () => {
  it('destaca palavras adicionadas e removidas no diff client-side', () => {
    const segmentos = calcularDiffPalavras(
      'Contrato mensal de R$ 1000',
      'Contrato anual de R$ 1200'
    );
    expect(segmentos.some((s) => s.tipo === 'removido' && s.texto.includes('mensal'))).toBe(true);
    expect(segmentos.some((s) => s.tipo === 'adicionado' && s.texto.includes('anual'))).toBe(true);
  });

  it('retorna apenas blocos realmente modificados em calcularDiffBlocos', () => {
    const originais: BlocoLayout[] = [
      {
        id: 'p1-b1',
        page: 1,
        bbox: [0, 0, 100, 20],
        font_size: 12,
        font_family: 'sans-serif',
        color: '#111111',
        align: 'left',
        original_markdown: 'Texto intacto',
      },
      {
        id: 'p1-b2',
        page: 1,
        bbox: [0, 30, 100, 50],
        font_size: 12,
        font_family: 'sans-serif',
        color: '#111111',
        align: 'left',
        original_markdown: 'Texto antigo',
      },
    ];

    const atuais: BlocoEditavel[] = [
      { id: 'p1-b1', page: 1, conteudo: 'Texto intacto' },
      { id: 'p1-b2', page: 1, conteudo: 'Texto atualizado' },
    ];

    const diffs = calcularDiffBlocos(originais, atuais);
    expect(diffs).toHaveLength(1);
    expect(diffs[0].blocoId).toBe('p1-b2');
  });

  it('conta corretamente trechos marcados com tarja LGPD ||...||', () => {
    const md = 'Nome: ||João Silva||, CPF: ||123.456.789-00||, Status: Ativo';
    expect(contarTarjasLgpd(md)).toBe(2);
  });
});
