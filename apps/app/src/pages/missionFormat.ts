const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
export const money = (value: number) => usd.format(value);
export const label = (value: string) => value.replace(/([a-z])([A-Z])/g, '$1 $2').replaceAll('_', ' ');
export const presetName = (value: string) => {
  const words = label(value).toLowerCase();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : '';
};
