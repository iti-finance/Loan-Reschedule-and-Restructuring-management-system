import { groupIndian, ungroup } from './format';

describe('groupIndian', () => {
  it('groups amounts the Indian way while typing', () => {
    expect(groupIndian('14000')).toBe('14,000');
    expect(groupIndian('3000000.5')).toBe('30,00,000.5');
    expect(groupIndian('100000.')).toBe('1,00,000.');     // a decimal point being typed stays
    expect(groupIndian('999')).toBe('999');
    expect(groupIndian('')).toBe('');
  });

  it('leaves input it cannot read as typed, for the field to flag', () => {
    expect(groupIndian('12a')).toBe('12a');
    expect(groupIndian('-5')).toBe('-5');
  });

  it('round-trips through ungroup', () => {
    expect(ungroup(groupIndian('2800000.25'))).toBe('2800000.25');
    expect(ungroup(' 28,000 ')).toBe('28000');
  });
});
