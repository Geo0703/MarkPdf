import { describe, expect, it } from 'vitest';

/**
 * Teste unitário base para validar o pipeline do Vitest no front-end.
 */
describe('MarkPDF — Validação do ambiente de testes', () => {
  it('deve formatar o nome de saída do arquivo editado corretamente', () => {
    const entrada = 'contrato-servicos.pdf';
    const saida = entrada.replace(/\.pdf$/i, '') + '-editado.pdf';
    expect(saida).toBe('contrato-servicos-editado.pdf');
  });
});
