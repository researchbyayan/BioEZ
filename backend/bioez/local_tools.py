"""Bounded, offline calculations. Heavy helpers load only for matching requests."""
import math
import re
from fractions import Fraction
from functools import lru_cache


def formula_info(text):
    if len(text)>100 or not re.fullmatch(r'[A-Za-z0-9()[\].]+',text):
        raise ValueError('Use a neutral molecular formula of at most 100 characters.')
    if any(int(number)>10000 for number in re.findall(r'\d+',text)):
        raise ValueError('Formula atom counts are too large.')
    from molmass import Formula
    f=Formula(text)
    composition=f.composition().asdict()
    return {'formula':f.formula,'mass':f.mass,'exact_mass':f.isotope.mass,'composition':{symbol:int(row[0]) for symbol,row in composition.items()}}


# Exact linear SI and common biology/chemistry units: (dimension, factor_to_base).
# Case-sensitive keys prevent Pint collisions (e.g. 'm' meter vs 'M' molar, 'C' coulomb vs 'degC').
_LINEAR_UNITS = {
    # Mass (base: g)
    'pg': ('mass', 1e-12), 'picogram': ('mass', 1e-12), 'picograms': ('mass', 1e-12),
    'ng': ('mass', 1e-9), 'nanogram': ('mass', 1e-9), 'nanograms': ('mass', 1e-9),
    'ug': ('mass', 1e-6), 'µg': ('mass', 1e-6), 'μg': ('mass', 1e-6), 'microgram': ('mass', 1e-6), 'micrograms': ('mass', 1e-6),
    'mg': ('mass', 1e-3), 'milligram': ('mass', 1e-3), 'milligrams': ('mass', 1e-3),
    'cg': ('mass', 1e-2), 'centigram': ('mass', 1e-2), 'centigrams': ('mass', 1e-2),
    'dg': ('mass', 1e-1), 'decigram': ('mass', 1e-1), 'decigrams': ('mass', 1e-1),
    'g': ('mass', 1.0), 'gram': ('mass', 1.0), 'grams': ('mass', 1.0),
    'kg': ('mass', 1e3), 'kilogram': ('mass', 1e3), 'kilograms': ('mass', 1e3),
    'lb': ('mass', 453.59237), 'lbs': ('mass', 453.59237), 'pound': ('mass', 453.59237), 'pounds': ('mass', 453.59237),
    'oz': ('mass', 28.349523125), 'ounce': ('mass', 28.349523125), 'ounces': ('mass', 28.349523125),
    'Da': ('mass', 1.66053906892e-24), 'dalton': ('mass', 1.66053906892e-24), 'daltons': ('mass', 1.66053906892e-24),
    'kDa': ('mass', 1.66053906892e-21), 'MDa': ('mass', 1.66053906892e-18),
    # Volume (base: L)
    'pL': ('volume', 1e-12), 'pl': ('volume', 1e-12), 'picoliter': ('volume', 1e-12), 'picoliters': ('volume', 1e-12), 'picolitre': ('volume', 1e-12), 'picolitres': ('volume', 1e-12),
    'nL': ('volume', 1e-9), 'nl': ('volume', 1e-9), 'nanoliter': ('volume', 1e-9), 'nanoliters': ('volume', 1e-9), 'nanolitre': ('volume', 1e-9), 'nanolitres': ('volume', 1e-9),
    'uL': ('volume', 1e-6), 'ul': ('volume', 1e-6), 'µL': ('volume', 1e-6), 'μL': ('volume', 1e-6), 'µl': ('volume', 1e-6), 'μl': ('volume', 1e-6),
    'microliter': ('volume', 1e-6), 'microliters': ('volume', 1e-6), 'microlitre': ('volume', 1e-6), 'microlitres': ('volume', 1e-6),
    'mL': ('volume', 1e-3), 'ml': ('volume', 1e-3), 'milliliter': ('volume', 1e-3), 'milliliters': ('volume', 1e-3), 'millilitre': ('volume', 1e-3), 'millilitres': ('volume', 1e-3),
    'cc': ('volume', 1e-3), 'cm^3': ('volume', 1e-3), 'cm**3': ('volume', 1e-3), 'cm3': ('volume', 1e-3),
    'cL': ('volume', 1e-2), 'cl': ('volume', 1e-2), 'centiliter': ('volume', 1e-2), 'centiliters': ('volume', 1e-2),
    'dL': ('volume', 1e-1), 'dl': ('volume', 1e-1), 'deciliter': ('volume', 1e-1), 'deciliters': ('volume', 1e-1),
    'L': ('volume', 1.0), 'l': ('volume', 1.0), 'liter': ('volume', 1.0), 'liters': ('volume', 1.0), 'litre': ('volume', 1.0), 'litres': ('volume', 1.0),
    'dm^3': ('volume', 1.0), 'dm**3': ('volume', 1.0), 'dm3': ('volume', 1.0),
    'm^3': ('volume', 1e3), 'm**3': ('volume', 1e3), 'm3': ('volume', 1e3),
    # Length (base: m)
    'pm': ('length', 1e-12), 'picometer': ('length', 1e-12), 'picometers': ('length', 1e-12),
    'angstrom': ('length', 1e-10), 'angstroms': ('length', 1e-10),
    'nm': ('length', 1e-9), 'nanometer': ('length', 1e-9), 'nanometers': ('length', 1e-9), 'nanometre': ('length', 1e-9), 'nanometres': ('length', 1e-9),
    'um': ('length', 1e-6), 'µm': ('length', 1e-6), 'μm': ('length', 1e-6), 'micrometer': ('length', 1e-6), 'micrometers': ('length', 1e-6), 'micron': ('length', 1e-6), 'microns': ('length', 1e-6),
    'mm': ('length', 1e-3), 'millimeter': ('length', 1e-3), 'millimeters': ('length', 1e-3), 'millimetre': ('length', 1e-3), 'millimetres': ('length', 1e-3),
    'cm': ('length', 1e-2), 'centimeter': ('length', 1e-2), 'centimeters': ('length', 1e-2), 'centimetre': ('length', 1e-2), 'centimetres': ('length', 1e-2),
    'dm': ('length', 1e-1), 'decimeter': ('length', 1e-1), 'decimeters': ('length', 1e-1),
    'm': ('length', 1.0), 'meter': ('length', 1.0), 'meters': ('length', 1.0), 'metre': ('length', 1.0), 'metres': ('length', 1.0),
    'km': ('length', 1e3), 'kilometer': ('length', 1e3), 'kilometers': ('length', 1e3), 'kilometre': ('length', 1e3), 'kilometres': ('length', 1e3),
    'in': ('length', 0.0254), 'inch': ('length', 0.0254), 'inches': ('length', 0.0254),
    'ft': ('length', 0.3048), 'foot': ('length', 0.3048), 'feet': ('length', 0.3048),
    'mi': ('length', 1609.344), 'mile': ('length', 1609.344), 'miles': ('length', 1609.344),
    # Amount of substance (base: mol)
    'fmol': ('amount', 1e-15), 'femtomole': ('amount', 1e-15), 'femtomoles': ('amount', 1e-15),
    'pmol': ('amount', 1e-12), 'picomole': ('amount', 1e-12), 'picomoles': ('amount', 1e-12),
    'nmol': ('amount', 1e-9), 'nanomole': ('amount', 1e-9), 'nanomoles': ('amount', 1e-9),
    'umol': ('amount', 1e-6), 'µmol': ('amount', 1e-6), 'μmol': ('amount', 1e-6), 'micromole': ('amount', 1e-6), 'micromoles': ('amount', 1e-6),
    'mmol': ('amount', 1e-3), 'millimole': ('amount', 1e-3), 'millimoles': ('amount', 1e-3),
    'mol': ('amount', 1.0), 'mole': ('amount', 1.0), 'moles': ('amount', 1.0),
    'kmol': ('amount', 1e3), 'kilomole': ('amount', 1e3), 'kilomoles': ('amount', 1e3),
    # Molarity (base: M = mol/L)
    'fM': ('molarity', 1e-15), 'femtomolar': ('molarity', 1e-15),
    'pM': ('molarity', 1e-12), 'picomolar': ('molarity', 1e-12),
    'nM': ('molarity', 1e-9), 'nanomolar': ('molarity', 1e-9), 'nmol/L': ('molarity', 1e-9), 'nmol/l': ('molarity', 1e-9),
    'uM': ('molarity', 1e-6), 'µM': ('molarity', 1e-6), 'μM': ('molarity', 1e-6), 'micromolar': ('molarity', 1e-6),
    'umol/L': ('molarity', 1e-6), 'µmol/L': ('molarity', 1e-6), 'μmol/L': ('molarity', 1e-6),
    'mM': ('molarity', 1e-3), 'millimolar': ('molarity', 1e-3), 'mmol/L': ('molarity', 1e-3), 'mmol/l': ('molarity', 1e-3),
    'M': ('molarity', 1.0), 'molar': ('molarity', 1.0), 'mol/L': ('molarity', 1.0), 'mol/l': ('molarity', 1.0),
    # Mass concentration (base: g/L)
    'pg/mL': ('mass_conc', 1e-9), 'pg/ml': ('mass_conc', 1e-9), 'ng/L': ('mass_conc', 1e-9), 'ng/l': ('mass_conc', 1e-9),
    'ng/mL': ('mass_conc', 1e-6), 'ng/ml': ('mass_conc', 1e-6), 'ug/L': ('mass_conc', 1e-6), 'µg/L': ('mass_conc', 1e-6), 'μg/L': ('mass_conc', 1e-6),
    'pg/uL': ('mass_conc', 1e-6), 'pg/µL': ('mass_conc', 1e-6), 'pg/μL': ('mass_conc', 1e-6),
    'ug/mL': ('mass_conc', 1e-3), 'µg/mL': ('mass_conc', 1e-3), 'μg/mL': ('mass_conc', 1e-3), 'ug/ml': ('mass_conc', 1e-3),
    'mg/L': ('mass_conc', 1e-3), 'mg/l': ('mass_conc', 1e-3), 'ng/uL': ('mass_conc', 1e-3), 'ng/µL': ('mass_conc', 1e-3), 'ng/μL': ('mass_conc', 1e-3),
    'mg/dL': ('mass_conc', 1e-2), 'mg/dl': ('mass_conc', 1e-2),
    'g/L': ('mass_conc', 1.0), 'g/l': ('mass_conc', 1.0), 'mg/mL': ('mass_conc', 1.0), 'mg/ml': ('mass_conc', 1.0),
    'ug/uL': ('mass_conc', 1.0), 'µg/µL': ('mass_conc', 1.0), 'μg/μL': ('mass_conc', 1.0), 'ug/ul': ('mass_conc', 1.0),
    'g/dL': ('mass_conc', 10.0), 'g/dl': ('mass_conc', 10.0),
    # Time (base: s)
    'ns': ('time', 1e-9), 'nanosecond': ('time', 1e-9), 'nanoseconds': ('time', 1e-9),
    'us': ('time', 1e-6), 'µs': ('time', 1e-6), 'μs': ('time', 1e-6), 'microsecond': ('time', 1e-6), 'microseconds': ('time', 1e-6),
    'ms': ('time', 1e-3), 'millisecond': ('time', 1e-3), 'milliseconds': ('time', 1e-3),
    's': ('time', 1.0), 'sec': ('time', 1.0), 'second': ('time', 1.0), 'seconds': ('time', 1.0),
    'min': ('time', 60.0), 'minute': ('time', 60.0), 'minutes': ('time', 60.0),
    'h': ('time', 3600.0), 'hr': ('time', 3600.0), 'hour': ('time', 3600.0), 'hours': ('time', 3600.0),
    'd': ('time', 86400.0), 'day': ('time', 86400.0), 'days': ('time', 86400.0),
    # Energy (base: J)
    'J': ('energy', 1.0), 'joule': ('energy', 1.0), 'joules': ('energy', 1.0),
    'kJ': ('energy', 1e3), 'kilojoule': ('energy', 1e3), 'kilojoules': ('energy', 1e3),
    'MJ': ('energy', 1e6), 'megajoule': ('energy', 1e6), 'megajoules': ('energy', 1e6),
    'cal': ('energy', 4.184), 'calorie': ('energy', 4.184), 'calories': ('energy', 4.184),
    'kcal': ('energy', 4184.0), 'kilocalorie': ('energy', 4184.0), 'kilocalories': ('energy', 4184.0),
    # Pressure (base: Pa)
    'Pa': ('pressure', 1.0), 'pascal': ('pressure', 1.0), 'pascals': ('pressure', 1.0),
    'kPa': ('pressure', 1e3), 'kilopascal': ('pressure', 1e3), 'kilopascals': ('pressure', 1e3),
    'MPa': ('pressure', 1e6), 'megapascal': ('pressure', 1e6), 'megapascals': ('pressure', 1e6),
    'mbar': ('pressure', 1e2), 'bar': ('pressure', 1e5),
    'atm': ('pressure', 101325.0), 'atmosphere': ('pressure', 101325.0), 'atmospheres': ('pressure', 101325.0),
    'torr': ('pressure', 101325.0 / 760.0), 'Torr': ('pressure', 101325.0 / 760.0),
    'mmHg': ('pressure', 133.322387415),
    'psi': ('pressure', 6894.757293168361),
}

_TEMP_UNITS = {
    'K': 'K', 'kelvin': 'K', 'degK': 'K',
    'degC': 'C', '°C': 'C', 'celsius': 'C', 'Celsius': 'C',
    'degF': 'F', '°F': 'F', 'fahrenheit': 'F', 'Fahrenheit': 'F',
}


def _fast_convert(value, source, target):
    """Exact fast-path conversion for common SI/biology units without loading pint."""
    src, dst = source.strip(), target.strip()
    t_src, t_dst = _TEMP_UNITS.get(src), _TEMP_UNITS.get(dst)
    l_src, l_dst = _LINEAR_UNITS.get(src), _LINEAR_UNITS.get(dst)
    if t_src and t_dst:
        if t_src == t_dst:
            return float(value)
        kelvin = value if t_src == 'K' else (value + 273.15 if t_src == 'C' else (value - 32.0) * 5.0 / 9.0 + 273.15)
        return float(kelvin if t_dst == 'K' else (kelvin - 273.15 if t_dst == 'C' else (kelvin - 273.15) * 9.0 / 5.0 + 32.0))
    if l_src and l_dst:
        if l_src[0] != l_dst[0]:
            raise ValueError(f'Cannot convert from {src} to {dst}.')
        return float(value * (l_src[1] / l_dst[1]))
    if (t_src and l_dst) or (l_src and t_dst):
        raise ValueError(f'Cannot convert from {src} to {dst}.')
    return None


@lru_cache(maxsize=1)
def _units():
    from pint import UnitRegistry
    return UnitRegistry(cache_folder=None)


def convert(value,source,target):
    if not math.isfinite(value) or abs(value)>1e100:
        raise ValueError('Value is outside the supported range.')
    for unit in (source,target):
        if len(unit)>60 or not re.fullmatch(r'[A-Za-zµμ°0-9 /*^.-]+',unit):
            raise ValueError('Unsupported unit expression.')
        if any(abs(int(n))>12 for n in re.findall(r'[-+]?\d+',unit)):
            raise ValueError('Unit exponents are too large.')
    fast=_fast_convert(value,source,target)
    if fast is not None:
        if not math.isfinite(fast):raise ValueError('Conversion is not finite.')
        return fast
    u=_units()
    converted=u.Quantity(value,source).to(target)
    result=float(converted.magnitude)
    if not math.isfinite(result):raise ValueError('Conversion is not finite.')
    return result


def balance(equation):
    """Unique neutral-species balance using exact rational elimination, not an ML solver."""
    sides=re.split(r'\s*(?:->|→|=)\s*',equation)
    if len(sides)!=2:raise ValueError('Use reactants -> products.')
    species=[side.split('+') for side in sides]
    species=[[re.sub(r'^\d+\s*','',part.strip()) for part in side] for side in species]
    left,right=species;names=left+right
    if not left or not right or not 2<=len(names)<=12:raise ValueError('Use 2 to 12 neutral species.')
    inventory=[formula_info(name)['composition'] for name in names]
    elements=sorted(set().union(*inventory));n=len(names)
    matrix=[[Fraction(counts.get(element,0)*(1 if i<len(left) else -1)) for i,counts in enumerate(inventory)] for element in elements]
    row=0;pivots=[]
    for col in range(n):
        pivot=next((i for i in range(row,len(matrix)) if matrix[i][col]),None)
        if pivot is None:continue
        matrix[row],matrix[pivot]=matrix[pivot],matrix[row]
        divisor=matrix[row][col];matrix[row]=[x/divisor for x in matrix[row]]
        for i in range(len(matrix)):
            if i!=row:
                factor=matrix[i][col];matrix[i]=[a-factor*b for a,b in zip(matrix[i],matrix[row])]
        pivots.append(col);row+=1
        if row==len(matrix):break
    free=[i for i in range(n) if i not in pivots]
    if len(free)!=1:raise ValueError('This equation has no unique balance with the supplied species.')
    values=[Fraction(0)]*n;values[free[0]]=Fraction(1)
    for i,col in reversed(list(enumerate(pivots))):values[col]=-sum(matrix[i][j]*values[j] for j in free)
    scale=math.lcm(*(v.denominator for v in values));coefficients=[int(v*scale) for v in values]
    if all(c<0 for c in coefficients):coefficients=[-c for c in coefficients]
    if any(c<=0 for c in coefficients):raise ValueError('The supplied reactant/product sides cannot be balanced as written.')
    divisor=math.gcd(*coefficients);coefficients=[c//divisor for c in coefficients]
    terms=[(str(c)+' ' if c!=1 else '')+name for c,name in zip(coefficients,names)]
    return ' + '.join(terms[:len(left)])+' → '+' + '.join(terms[len(left):])


def answer(question):
    """Only intercept unambiguous standalone tool requests; leave other tutoring to the model."""
    text=re.sub(r'^\s*/calc\s+','',question,flags=re.I).strip().rstrip('?.')
    if len(text)>350:return None
    match=re.fullmatch(r'(?:convert\s+)?([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?)\s+(.+?)\s+(?:to|in)\s+([A-Za-zµμ°][A-Za-zµμ°0-9 /*^.-]*)',text,re.I)
    element=re.fullmatch(r'(?:atomic|element) properties (?:of\s+)?([A-Za-z]+)',text,re.I)
    mass=re.fullmatch(r'(?:molar|molecular|exact) mass (?:of\s+)?([A-Z][A-Za-z0-9()[\].]*)',text)
    equation=re.fullmatch(r'(?:balance|balance the equation)\s+([A-Za-z0-9()[\].+ =→>-]+)',text,re.I)
    if not (match or mass or equation or element):return None
    try:
        if element:
            from molmass.elements import ELEMENTS
            name=element[1].lower()
            item=next((e for e in ELEMENTS if e.symbol.lower()==name or e.name.lower()==name),None)
            if item is None:return None
            return (f'**{item.name} ({item.symbol})**. Offline elemental reference from Molmass.\n\n'
                    f'| Property | Value |\n|---|---|\n| Atomic number | {item.number} |\n| Standard atomic weight | {item.mass} |\n| Group / period | {item.group} / {item.period} |\n| Electron configuration | {item.eleconfig} |\n| Electronegativity (Pauling) | {item.eleneg or "Not available"} |')
        if match:
            value=float(match[1]);result=convert(value,match[2],match[3])
            return f'Using compatible units and local unit conversion:\n\n**Answer:** {value:g} {match[2]} = **{result:.8g} {match[3]}**.'
        if mass:
            facts=formula_info(mass[1]);exact=text.startswith('exact')
            return f'Calculated locally from the elemental composition of {facts["formula"]}.\n\n**Answer:** {facts["exact_mass"] if exact else facts["mass"]:.6f} {"Da (monoisotopic mass)" if exact else "g/mol (average molar mass)"}.'
        result=balance(equation[1])
        return f'Balanced locally by conserving every element with positive integer coefficients:\n\n**Answer:** {result}\n\nAtom balance alone does not establish that a reaction occurs.'
    except Exception:
        return 'This local calculation could not be completed reliably. Check the formula, compatible units, or reactant/product sides. Ionic and underdetermined balances require a more specific question.'
