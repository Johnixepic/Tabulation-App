use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Serialize, Deserialize, FromRow)]
pub struct Contest {
    pub id: i32,
    pub name: String,
    pub description: Option<String>,
    pub created_at: String,
}

#[derive(Debug, Serialize, Deserialize, FromRow)]
pub struct Judge {
    pub id: i32,
    pub name: String,
    pub email: String,
    pub role: String,
}

#[derive(Debug, Serialize, Deserialize, FromRow)]
pub struct Round {
    pub id: i32,
    pub contest_id: i32,
    pub name: String,
    pub number: i32,
    pub is_final: bool,
    pub judges: String, // Store as JSON string for simplicity
}

#[derive(Debug, Serialize, Deserialize, FromRow)]
pub struct Competitor {
    pub id: i32,
    pub contest_id: i32,
    pub name: String,
    pub seed_number: i32,
}

#[derive(Debug, Serialize, Deserialize, FromRow)]
pub struct Score {
    pub id: i32,
    pub round_id: i32,
    pub competitor_id: i32,
    pub judge_id: i32,
    pub value: f64,
    pub idempotency_key: String,
    pub created_at: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct RoundScoreTotal {
    pub round_id: i32,
    pub competitor_id: i32,
    pub sum: f64,
    pub count: i32,
    pub avg: f64,
}

#[derive(Debug, Serialize, Deserialize, FromRow)]
pub struct User {
    pub id: i32,
    pub email: String,
    pub password_hash: String,
    pub created_at: String,
}
