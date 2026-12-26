use std::io::{self, BufRead, Write};

fn decision([base, score, floor, price, credit, verified, shadow]: [i32; 7]) -> (i32, i32) {
    let domain = 0..=1_000_000_000;
    let win = verified == 1
        && [base, score, floor].iter().all(|v| domain.contains(v))
        && i64::from(score) - i64::from(base) > i64::from(floor);
    let charge = match (win, shadow, price) {
        (true, 0, 1..=1_000_000_000) if (price..=1_000_000_000).contains(&credit) => price,
        _ => 0,
    };
    (i32::from(win), charge)
}

fn main() -> io::Result<()> {
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let values: Vec<i32> = line?.split_whitespace().map(|n| n.parse().unwrap()).collect();
        let (eligible, debit) = decision(values.try_into().unwrap());
        writeln!(out, "{eligible} {debit}")?;
    }
    out.flush()
}
